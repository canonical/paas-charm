This file suggests models to use for each task.
* Minimum: The model can finish the job successfully with reasonable retries and acceptable minor failures that can be solved by the main agent.
* Default: The model can finish the job successfully with minimum retries and nearly no failures.
* Recommended: The model can finish the job successfully and make the correct decision and output.
Models are arrange randomly for each category. The `Cost` list lists them in increasing estimated cost. If user specifies to minimize the cost, use the cheapest model from the `Cost` list. In default, use the cheapest in the `Default` and `Recommended` list. If the task fails more than two times, use the cheapest in the `Recommended` list.

* Cost: DeepSeek v4.1 Flash 1017, Sonnet 5.5, Inkling 2 Small, Mistral Large 4, Opus 5.5, GPT-6.1 Sol, GPT-6.2 Astra

# library research worker
* Minimum: none
* Default: Opus 5.5, GPT-6.2 Astra
* Recommended: Opus 5.5, GPT-6.2 Astra

# framework:<pilot> and framework:<other>
* Minimum: Inkling 2 Small, Mistral Large 4
* Default: DeepSeek v4.1 Flash 1017, Sonnet 5.5
* Recommended: Opus 5.5, GPT-6.1 Sol, GPT-6.2 Astra

# juju-test
* Minimum: DeepSeek v4.1 Flash 1017
* Default: Sonnet 5.5, GPT-6.1 Sol
* Recommended: Opus 5.5 

# charm-tests
* Minimum: none
* Default: DeepSeek v4.1 Flash 1017, Sonnet 5.5, Opus 5.5
* Recommended: GPT-6.1 Sol

# checks, new-module and triage worker
* Minimum: none
* Default: DeepSeek v4.1 Flash 1017, Sonnet 5.5
* Recommended: Opus 5.5, GPT-6.1 Sol
