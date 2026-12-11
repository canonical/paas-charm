/*
 * Copyright 2026 Canonical Ltd.
 * See LICENSE file for licensing details.
 */

const { Client } = require("@opensearch-project/opensearch");

// The relation asks the provider for the index, but the sample app decides it itself.
const OPENSEARCH_INDEX = "expressjs-k8s";

/* Build a client from the relation's settings, or return null without the relation. */
function getClient() {
  const endpoints = process.env.OPENSEARCH_ENDPOINTS;
  if (!endpoints) {
    return null;
  }

  return new Client({
    nodes: endpoints
      .split(",")
      .map((endpoint) => `https://${endpoint.trim()}`),
    auth: {
      username: process.env.OPENSEARCH_USERNAME,
      password: process.env.OPENSEARCH_PASSWORD,
    },
    ssl: {
      ca: process.env.OPENSEARCH_TLS_CA,
      rejectUnauthorized: true,
    },
  });
}

/* Create the index if it is missing, tolerating another unit creating it at the same time. */
async function ensureIndex(client) {
  const exists = async () =>
    (await client.indices.exists({ index: OPENSEARCH_INDEX })).body;

  if (await exists()) {
    return;
  }

  try {
    await client.indices.create({ index: OPENSEARCH_INDEX });
  } catch (error) {
    if (!(await exists())) {
      throw error;
    }
  }
}

module.exports = { getClient, ensureIndex, OPENSEARCH_INDEX };
