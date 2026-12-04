// Copyright 2025 Canonical Ltd.
// See LICENSE file for licensing details.

package main

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"go-app/internal/service"
	"io"
	"log"
	"net/http"
	"net/mail"
	"net/smtp"
	"net/url"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	_ "github.com/jackc/pgx/v5/stdlib"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"

	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracehttp"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/trace"

	. "github.com/openfga/go-sdk/client"
	"github.com/openfga/go-sdk/credentials"

	"github.com/gorilla/sessions"
	"github.com/markbates/goth"
	"github.com/markbates/goth/gothic"
	"github.com/markbates/goth/providers/openidConnect"

	"github.com/opensearch-project/opensearch-go/v4"
	"github.com/opensearch-project/opensearch-go/v4/opensearchapi"
)

// OIDC-specific constants for the session store
const (
	maxAge      = 86400 * 30 // 30 days
	SessionName = "_user_session"
)

// The relation asks the provider for the index, but the sample app decides it itself.
const opensearchIndex = "go-k8s"

// Config holds all application configuration, read once from the environment.
type Config struct {
	BaseURL     string
	BasePath    string
	LoginURL    string
	Provider    string
	Port        string
	MetricsPort string
	MetricsPath string
}

// NewConfig creates a new Config struct from environment variables.
func NewConfig() (Config, error) {
	baseURLStr := os.Getenv("APP_BASE_URL")
	if baseURLStr == "" {
		return Config{}, errors.New("APP_BASE_URL environment variable must be set")
	}

	baseURL, err := url.Parse(baseURLStr)
	if err != nil {
		return Config{}, fmt.Errorf("invalid APP_BASE_URL: %w", err)
	}

	basePath := baseURL.Path
	if basePath == "" {
		basePath = "/"
	}

	provider := "openid-connect" // Default provider name for goth

	port, found := os.LookupEnv("PORT")
	if !found {
		port = "8080"
	}
	metricsPort, found := os.LookupEnv("METRICS_PORT")
	if !found {
		metricsPort = "8080"
	}
	metricsPath, found := os.LookupEnv("METRICS_PATH")
	if !found {
		metricsPath = "/metrics"
	}

	return Config{
		BaseURL:     strings.TrimSuffix(baseURLStr, "/"),
		BasePath:    basePath,
		Provider:    provider,
		LoginURL:    fmt.Sprintf("%s/login/%s", strings.TrimSuffix(baseURLStr, "/"), provider),
		Port:        port,
		MetricsPort: metricsPort,
		MetricsPath: metricsPath,
	}, nil
}

type mainHandler struct {
	counter prometheus.Counter
	service service.Service
	config  Config
	store   sessions.Store

	opensearchEndpoints string
	opensearchUsername  string
	opensearchPassword  string
	opensearchTLSCA     string
}

// serveHelloWorld now acts as the main landing page with a login link.
func (h mainHandler) serveHelloWorld(w http.ResponseWriter, r *http.Request) {
	h.counter.Inc()
	log.Printf("Counter %#v\n", h.counter)
	fmt.Fprintf(w, "Hello, World!")
}

func handleError(w http.ResponseWriter, error_message error) {
	w.WriteHeader(http.StatusInternalServerError)
	w.Header().Set("Content-Type", "application/json")
	resp := make(map[string]string)
	resp["message"] = error_message.Error()
	jsonResp, err := json.Marshal(resp)
	if err != nil {
		log.Fatalf("Error happened in JSON marshal. Err: %s", err)
	}
	w.Write(jsonResp)
}

func (h mainHandler) serveOpenFgaListAuthorizationModels(w http.ResponseWriter, r *http.Request) {
	h.counter.Inc()
	log.Printf("Counter %#v\n", h.counter)

	fgaClient, err := NewSdkClient(&ClientConfiguration{
		ApiUrl:  os.Getenv("FGA_HTTP_API_URL"),
		StoreId: os.Getenv("FGA_STORE_ID"),
		Credentials: &credentials.Credentials{
			Method: credentials.CredentialsMethodApiToken,
			Config: &credentials.Config{
				ApiToken: os.Getenv("FGA_TOKEN"),
			},
		},
	})
	if err != nil {
		handleError(w, err)
	}

	_, err = fgaClient.ReadAuthorizationModels(context.Background()).Execute()
	if err != nil {
		handleError(w, err)
	}

	fmt.Fprintf(w, "Listed authorization models")
}

func (h mainHandler) serveMail(w http.ResponseWriter, r *http.Request) {
	h.counter.Inc()
	log.Printf("Counter %#v\n", h.counter)

	from := mail.Address{Name: "", Address: "tester@example.com"}
	to := mail.Address{Name: "", Address: "test@example.com"}
	subj := "hello"
	body := "Hello world!"

	// Setup headers
	headers := make(map[string]string)
	headers["From"] = from.String()
	headers["To"] = to.String()
	headers["Subject"] = subj

	// Setup message
	message := ""
	for k, v := range headers {
		message += fmt.Sprintf("%s: %s\r\n", k, v)
	}
	message += "\r\n" + body

	// Connect to the SMTP Server
	smtp_host, _ := os.LookupEnv("SMTP_HOST")
	smtp_port, _ := os.LookupEnv("SMTP_PORT")
	smtp_servername := smtp_host + ":" + smtp_port
	smtp_user, _ := os.LookupEnv("SMTP_USER")
	smtp_domain, _ := os.LookupEnv("SMTP_DOMAIN")
	smtp_password, _ := os.LookupEnv("SMTP_PASSWORD")
	auth := smtp.PlainAuth("", smtp_user+"@"+smtp_domain, smtp_password, smtp_host)
	smtp_transport_security, _ := os.LookupEnv("SMTP_TRANSPORT_SECURITY")
	c, err := smtp.Dial(smtp_servername)
	defer c.Quit()
	if err != nil {
		handleError(w, err)
	}
	if smtp_transport_security == "starttls" {
		// TLS config
		tlsconfig := &tls.Config{
			InsecureSkipVerify: true,
			ServerName:         smtp_host,
		}
		c.StartTLS(tlsconfig)
	}

	// Auth
	if smtp_transport_security == "tls" {
		if err = c.Auth(auth); err != nil {
			handleError(w, err)
		}
	}

	// To && From
	if err = c.Mail(from.Address); err != nil {
		handleError(w, err)
	}

	if err = c.Rcpt(to.Address); err != nil {
		handleError(w, err)
	}

	// Data
	m, err := c.Data()
	if err != nil {
		handleError(w, err)
	}

	_, err = m.Write([]byte(message))
	if err != nil {
		handleError(w, err)
	}

	err = m.Close()
	if err != nil {
		handleError(w, err)
	}

	fmt.Fprintf(w, "Sent")
}

func (h mainHandler) serveUserDefinedConfig(w http.ResponseWriter, r *http.Request) {
	h.counter.Inc()

	w.Header().Set("Content-Type", "application/json")

	user_defined_config, found := os.LookupEnv("APP_USER_DEFINED_CONFIG")
	if !found {
		json.NewEncoder(w).Encode(nil)
		return
	}
	json.NewEncoder(w).Encode(user_defined_config)
}

func (h mainHandler) servePostgresql(w http.ResponseWriter, r *http.Request) {
	err := h.service.CheckPostgresqlMigrateStatus()
	if err != nil {
		log.Printf(err.Error())
		io.WriteString(w, "FAILURE")
		return
	} else {
		io.WriteString(w, "SUCCESS")
	}
}

// OIDC-specific: callback handler now shows the user data directly.
func (h mainHandler) serveAuthCallback(w http.ResponseWriter, r *http.Request) {
	user, err := gothic.CompleteUserAuth(w, r)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	session, err := h.store.New(r, SessionName)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	userMap := map[string]string{
		"email":    user.Email,
		"provider": user.Provider,
	}

	userData, err := json.Marshal(userMap)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	session.Values["user"] = userData
	err = h.store.Save(r, w, session)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	profileURL := h.config.BaseURL + "/profile"
	w.Header().Set("Location", profileURL)
	w.WriteHeader(http.StatusTemporaryRedirect)
}

// OIDC-specific: logout handler
func (h mainHandler) serveLogout(w http.ResponseWriter, r *http.Request) {
	gothic.Logout(w, r)
	session, err := h.store.New(r, SessionName)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	// Set MaxAge to -1. This effectively deletes the cookie.
	session.Options.MaxAge = -1
	err = h.store.Save(r, w, session)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	homeURL := h.config.BaseURL
	if homeURL == "" {
		homeURL = "/"
	}
	w.Header().Set("Location", homeURL)
	w.WriteHeader(http.StatusTemporaryRedirect)
}

func (h mainHandler) serveProfile(w http.ResponseWriter, r *http.Request) {
	session, err := h.store.Get(r, SessionName)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	userData, ok := session.Values["user"]
	if !ok {
		http.Error(w, "User not authenticated.", http.StatusForbidden)
		return
	}

	userDataBytes, ok := userData.([]byte)
	if !ok {
		http.Error(w, "User data in session is of unexpected type", http.StatusInternalServerError)
		return
	}

	var userMap map[string]interface{}
	err = json.Unmarshal(userDataBytes, &userMap)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	logoutURL := fmt.Sprintf("%s/logout/%s", h.config.BaseURL, userMap["provider"])

	fmt.Fprintf(w, `<!DOCTYPE html>
<html>
<head>
    <title>Profile</title>
    <style>
        body { font-family: sans-serif; margin: 2em; background-color: #f4f4f9; color: #333; }
        h1 { color: #0056b3; }
        pre { background-color: #eef; padding: 1em; border-radius: 5px; border: 1px solid #ddd; white-space: pre-wrap; word-wrap: break-word; }
        a { color: #007bff; text-decoration: none; }
        a:hover { text-decoration: underline; }
    </style>
</head>
<body>
    <h1>Welcome, %s!</h1>
    <p><a href="%s">Logout</a></p>
    <h2>Your OIDC Data:</h2>
    <pre>%s</pre>
</body>
</html>`, userMap["email"].(string), logoutURL, userMap)
}

var tp *sdktrace.TracerProvider

// initTracer creates and registers trace provider instance.
func initTracer(ctx context.Context) error {
	exp, err := otlptracehttp.New(ctx)
	if err != nil {
		return fmt.Errorf("failed to initialize stdouttrace exporter: %w", err)
	}
	bsp := sdktrace.NewBatchSpanProcessor(exp)
	tp = sdktrace.NewTracerProvider(
		sdktrace.WithSampler(sdktrace.AlwaysSample()),
		sdktrace.WithSpanProcessor(bsp),
	)
	otel.SetTracerProvider(tp)
	return nil
}

func (h *mainHandler) serveRabbitMQ(w http.ResponseWriter, r *http.Request) {
	err := h.service.CheckRabbitMQStatus()
	if err != nil {
		log.Printf("RabbitMQ Error: %v", err)
		http.Error(w, "RabbitMQ Connection Failure", http.StatusInternalServerError)
		return
	}
	fmt.Fprintf(w, "RabbitMQ Connection SUCCESS")
}

// openSearchClient builds a client from the relation data, so that the app starts without it.
func (h *mainHandler) openSearchClient() (*opensearchapi.Client, error) {
	if h.opensearchEndpoints == "" {
		return nil, errors.New("OPENSEARCH_ENDPOINTS not set")
	}
	var addresses []string
	for _, endpoint := range strings.Split(h.opensearchEndpoints, ",") {
		addresses = append(addresses, "https://"+strings.TrimSpace(endpoint))
	}
	return opensearchapi.NewClient(opensearchapi.Config{
		Client: opensearch.Config{
			Addresses: addresses,
			Username:  h.opensearchUsername,
			Password:  h.opensearchPassword,
			CACert:    []byte(h.opensearchTLSCA),
		},
	})
}

// checkOpenSearchStatus creates the index if it's missing and counts its documents.
func (h *mainHandler) checkOpenSearchStatus(ctx context.Context) error {
	client, err := h.openSearchClient()
	if err != nil {
		return err
	}

	resp, err := client.Indices.Exists(ctx, opensearchapi.IndicesExistsReq{Indices: []string{opensearchIndex}})
	if err != nil {
		if resp == nil || resp.StatusCode != http.StatusNotFound {
			return fmt.Errorf("failed to check index %s: %w", opensearchIndex, err)
		}
		_, err := client.Indices.Create(ctx, opensearchapi.IndicesCreateReq{Index: opensearchIndex})
		if err != nil {
			// Another unit may have created the index at the same time.
			if _, existsErr := client.Indices.Exists(ctx, opensearchapi.IndicesExistsReq{Indices: []string{opensearchIndex}}); existsErr != nil {
				return fmt.Errorf("failed to create index %s: %w", opensearchIndex, err)
			}
		}
	}

	if _, err := client.Indices.Count(ctx, &opensearchapi.IndicesCountReq{Indices: []string{opensearchIndex}}); err != nil {
		return fmt.Errorf("failed to count documents in index %s: %w", opensearchIndex, err)
	}
	return nil
}

func (h *mainHandler) serveOpenSearch(w http.ResponseWriter, r *http.Request) {
	if err := h.checkOpenSearchStatus(r.Context()); err != nil {
		log.Printf("OpenSearch Error: %v", err)
		w.WriteHeader(http.StatusInternalServerError)
		fmt.Fprint(w, "FAILURE")
		return
	}
	fmt.Fprint(w, "SUCCESS")
}

func (h *mainHandler) RabbitMQSend(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}
	err := h.service.RabbitMQSend()
	if err != nil {
		log.Printf("Send error: %v", err)
		w.WriteHeader(http.StatusInternalServerError)
		fmt.Fprint(w, "FAIL")
		return
	}
	fmt.Fprint(w, "SUCCESS")
}

func (h *mainHandler) RabbitMQReceive(w http.ResponseWriter, r *http.Request) {
	result, err := h.service.RabbitMQReceive()
	if err != nil {
		log.Printf("Receive error: %v", err)
	}
	fmt.Fprint(w, result)
}

func (h *mainHandler) RabbitMQSendHA(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost && r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}
	unitStr := r.URL.Query().Get("unit")
	if unitStr == "" {
		http.Error(w, "Missing unit query parameter", http.StatusBadRequest)
		return
	}
	unit, err := strconv.Atoi(unitStr)
	if err != nil || unit < 0 {
		http.Error(w, "Invalid unit query parameter", http.StatusBadRequest)
		return
	}

	err = h.service.RabbitMQSendToUnit(unit)
	if err != nil {
		log.Printf("Send HA error: %v", err)
		w.WriteHeader(http.StatusInternalServerError)
		fmt.Fprint(w, "FAIL")
		return
	}
	fmt.Fprint(w, "SUCCESS")
}

func (h *mainHandler) RabbitMQReceiveHA(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
		return
	}
	unitStr := r.URL.Query().Get("unit")
	if unitStr == "" {
		http.Error(w, "Missing unit query parameter", http.StatusBadRequest)
		return
	}
	unit, err := strconv.Atoi(unitStr)
	if err != nil || unit < 0 {
		http.Error(w, "Invalid unit query parameter", http.StatusBadRequest)
		return
	}

	result, err := h.service.RabbitMQReceiveFromUnit(unit)
	if err != nil {
		log.Printf("Receive HA error: %v", err)
	}
	fmt.Fprint(w, result)
}

func (h *mainHandler) registerOIDC(mux *http.ServeMux) {
	redirectPath := os.Getenv("APP_OIDC_REDIRECT_PATH")
	if redirectPath == "" {
		return
	}

	// OIDC-specific: setup gothic session store
	key, found := os.LookupEnv("APP_SECRET_KEY")
	if !found || key == "" {
		log.Fatal("APP_SECRET_KEY environment variable must be set.")
	}
	store := sessions.NewCookieStore([]byte(key))
	store.MaxAge(maxAge)
	store.Options.Path = h.config.BasePath
	store.Options.HttpOnly = true
	gothic.Store = store
	h.store = store

	log.Printf("Session cookie configured with Path: %s and Secure: %t and SameSite: %d", store.Options.Path, store.Options.Secure, store.Options.SameSite)

	// Do not do this in production!
	// This disables SSL verification.
	http.DefaultTransport.(*http.Transport).TLSClientConfig = &tls.Config{InsecureSkipVerify: true}

	// Construct the full redirect URL.
	redirectURL := h.config.BaseURL + redirectPath
	log.Println("Using Redirect URL:", redirectURL)

	// OIDC-specific: setup the openid-connect provider
	oidcProvider, err := openidConnect.NewCustomisedURL(
		os.Getenv("APP_OIDC_CLIENT_ID"),
		os.Getenv("APP_OIDC_CLIENT_SECRET"),
		redirectURL,
		os.Getenv("APP_OIDC_AUTHORIZE_URL"),
		os.Getenv("APP_OIDC_ACCESS_TOKEN_URL"),
		os.Getenv("APP_OIDC_API_BASE_URL"),
		os.Getenv("APP_OIDC_USER_URL"),
		"", // endSessionEndpointURL
		strings.Split(os.Getenv("APP_OIDC_SCOPES"), " ")...,
	)
	if err != nil {
		log.Fatalf("Failed to create OIDC provider: %v", err)
	}

	goth.UseProviders(oidcProvider)
	log.Println("Registered OIDC provider:", oidcProvider.Name())
	mux.HandleFunc("/auth/{provider}/callback", h.serveAuthCallback)
	mux.HandleFunc("/logout/{provider}", h.serveLogout)
	mux.HandleFunc("/login/{provider}", gothic.BeginAuthHandler)
	mux.HandleFunc("/profile", h.serveProfile)
}

func main() {
	config, err := NewConfig()
	if err != nil {
		log.Fatalf("Configuration error: %v", err)
	}

	ctx := context.Background()
	// initialize trace provider.
	if err := initTracer(ctx); err != nil {
		log.Printf(err.Error())
	}

	// Create a named tracer with package path as its name.
	tracer := tp.Tracer("example.com/go-app")
	defer func() { _ = tp.Shutdown(ctx) }()
	var span trace.Span
	ctx, span = tracer.Start(ctx, "operation")
	defer span.End()
	span.AddEvent("Nice operation!", trace.WithAttributes(attribute.Int("bogons", 100)))
	if err := service.SubOperation(ctx); err != nil {
		panic(err)
	}

	requestCounter := prometheus.NewCounter(
		prometheus.CounterOpts{
			Name: "request_count",
			Help: "No of request handled",
		})
	postgresqlURL := os.Getenv("POSTGRESQL_DB_CONNECT_STRING")
	rabbitmqURL := os.Getenv("RABBITMQ_CONNECT_STRING")
	rabbitmqURLS := strings.Split(os.Getenv("RABBITMQ_CONNECT_STRINGS"), ",")

	mux := http.NewServeMux()
	mainHandler := mainHandler{
		counter: requestCounter,
		service: service.Service{
			PostgresqlURL: postgresqlURL,
			RabbitMQURL:   rabbitmqURL,
			RabbitMQURLS:  rabbitmqURLS,
		},
		config:              config,
		opensearchEndpoints: os.Getenv("OPENSEARCH_ENDPOINTS"),
		opensearchUsername:  os.Getenv("OPENSEARCH_USERNAME"),
		opensearchPassword:  os.Getenv("OPENSEARCH_PASSWORD"),
		opensearchTLSCA:     os.Getenv("OPENSEARCH_TLS_CA"),
	}
	mux.HandleFunc("/{$}", mainHandler.serveHelloWorld)
	mux.HandleFunc("/send_mail", mainHandler.serveMail)
	mux.HandleFunc("/openfga/list-authorization-models", mainHandler.serveOpenFgaListAuthorizationModels)
	mux.HandleFunc("/env/user-defined-config", mainHandler.serveUserDefinedConfig)
	mux.HandleFunc("/postgresql/migratestatus", mainHandler.servePostgresql)
	mux.HandleFunc("/rabbitmq/status", mainHandler.serveRabbitMQ) // New route
	mux.HandleFunc("/rabbitmq/send", mainHandler.RabbitMQSend)
	mux.HandleFunc("/rabbitmq/receive", mainHandler.RabbitMQReceive)
	mux.HandleFunc("/rabbitmq/send_ha", mainHandler.RabbitMQSendHA)
	mux.HandleFunc("/rabbitmq/receive_ha", mainHandler.RabbitMQReceiveHA)
	mux.HandleFunc("/opensearch/status", mainHandler.serveOpenSearch)

	mainHandler.registerOIDC(mux)

	if config.MetricsPort != config.Port {
		prometheus.MustRegister(requestCounter)

		prometheusMux := http.NewServeMux()
		prometheusMux.Handle(config.MetricsPath, promhttp.Handler())
		prometheusServer := &http.Server{
			Addr:    ":" + config.MetricsPort,
			Handler: prometheusMux,
		}
		go func() {
			if err := prometheusServer.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
				log.Fatalf("Prometheus HTTP server error: %v", err)
			}
			log.Println("Prometheus HTTP Stopped serving new connections.")
		}()
	} else {
		mux.Handle(config.MetricsPath, promhttp.Handler())
	}

	server := &http.Server{
		Addr:    ":" + config.Port,
		Handler: mux,
	}
	go func() {
		if err := server.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
			log.Fatalf("HTTP server error: %v", err)
		}
		log.Println("Stopped serving new connections.")
	}()

	sigChan := make(chan os.Signal, 1)
	signal.Notify(sigChan, syscall.SIGINT, syscall.SIGTERM)
	<-sigChan

	shutdownCtx, shutdownRelease := context.WithTimeout(context.Background(), 10*time.Second)
	defer shutdownRelease()

	if err := server.Shutdown(shutdownCtx); err != nil {
		log.Fatalf("HTTP shutdown error: %v", err)
	}
	log.Println("Graceful shutdown complete.")
}
