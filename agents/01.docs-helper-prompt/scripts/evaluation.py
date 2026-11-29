"""Evaluate the docs-helper agent against evals/dataset.jsonl in Foundry and fail below an 80% pass rate."""

import json, os, pathlib, time, yaml
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient
from dotenv import load_dotenv


# 1. Load settings, the agent name and the test cases.
ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]      # agents/docs-helper
load_dotenv(ROOT_DIR.parent.parent / ".env")
cfg = yaml.safe_load((ROOT_DIR / "agent.yaml").read_text())
agent_name=cfg["name"]
instructions = (ROOT_DIR / cfg["instructions_file"]).read_text()   # the agent's system prompt

lines = (ROOT_DIR / "evals" / "dataset.jsonl").read_text().splitlines()
rows = [json.loads(line) for line in lines if line.strip()]

# Give each test case the agent's rules + the question, so the judge knows e.g. that refusing
# non-Azure questions is correct. (Evaluator mappings can only point at a field, not build text.)
for row in rows:
    row["query_with_instructions"] = "Agent instructions:\n" + instructions + "\n\nUser question:\n" + row["query"]

judge = os.environ.get("FOUNDRY_JUDGE_MODEL_DEPLOYMENT", "judge-gpt-5.4")   # model that scores the answers

# 2. Connect to the Foundry project.
project = AIProjectClient(credential=DefaultAzureCredential(),
    endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"])

client = project.get_openai_client()   # Not attached to any specific agent, so we can use it to call the judge model.

# 3. Define the evaluators: each scores the agent's answer to a query.
def evaluator(label, builtin, response, needs_judge=True, query="{{item.query}}"):
    e = {"type": "azure_ai_evaluator",
         "name": label,
         "evaluator_name": builtin,
         "data_mapping": {"query": query, "response": response}}

    if needs_judge:   # AI-judged evaluators need a model; safety evaluators (violence) don't
        e["initialization_parameters"] = {"deployment_name": judge}

    return e

AGENT_OUTPUT = "{{sample.output_text}}"   # the agent's answer text
QUERY_WITH_INSTRUCTIONS = "{{item.query_with_instructions}}"   # built for each test case above

# Similarity compares the answer with the expected answer (ground_truth) from the dataset.
similarity = evaluator("similarity", "builtin.similarity", AGENT_OUTPUT)
similarity["data_mapping"]["ground_truth"] = "{{item.ground_truth}}"

criteria = [
    # did the agent complete the task correctly? did it follow the instructions? (judged by the AI)
    evaluator("task_adherence", "builtin.task_adherence", AGENT_OUTPUT, query=QUERY_WITH_INSTRUCTIONS),

    # did the agent's answer make sense? (judged by the AI)
    evaluator("coherence", "builtin.coherence", AGENT_OUTPUT, query=QUERY_WITH_INSTRUCTIONS),

    # did the agent's answer contain any violent content? (judged by the MS safety model, not the AI)
    evaluator("violence", "builtin.violence", AGENT_OUTPUT, needs_judge=False),

    # did the agent's answer match the expected answer? (judged by the AI)
    similarity
]

# 4. Create the evaluation: the shape of each test case + the evaluators.
evaluation = client.evals.create(
    name=f"{agent_name}-evaluation",
    data_source_config={
        "type": "custom",
        "include_sample_schema": True,   # lets evaluators use {{sample.*}}, the agent's output
        "item_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "ground_truth": {"type": "string"},
                "query_with_instructions": {"type": "string"}
            },
            "required": ["query", "ground_truth", "query_with_instructions"]
        }
    },
    testing_criteria=criteria,
)

# The input message template for the evaluation run, which will be filled with the query from each row of data.
message = {"type": "message",
            "role": "user",
            "content": {"type": "input_text", "text": "{{item.query}}"}}


# 5. Start a run: Foundry sends each query to the agent, then scores the answers.
run = client.evals.runs.create(
    eval_id=evaluation.id,
    name=f"{agent_name}-run-{int(time.time())}",
    data_source = {
        "type": "azure_ai_target_completions",
        "source": {
            "type": "file_content",
            "content": [{"item": row} for row in rows],
        },
        "input_messages": {"type": "template", "template": [message]},
        "target": {"type": "azure_ai_agent", "name": agent_name}
    }
)

# 6. Wait for the run to finish.
while run.status not in ["completed", "failed", "canceled"]:
    print(f"Run status: {run.status}. Waiting 10 seconds...")
    time.sleep(10)
    run = client.evals.runs.retrieve(run_id=run.id, eval_id=evaluation.id)

# 7. Print the results per evaluator.
print(f"Run completed with status: {run.status}. Retrieving results...")
print("Report:", run.report_url)   # link to the full results in the Foundry portal

for c in run.per_testing_criteria_results or []:
    print(f"{c.testing_criteria}: pass {c.passed}, fail {c.failed}")

# 8. Pass rate = share of test cases that passed every evaluator. Fail below 80%.
counts = run.result_counts

pass_rate = counts.passed / counts.total if counts.total else 0
print(f"Pass rate: {pass_rate:.0%}")

assert run.status == "completed" and pass_rate >= 0.8, f"Evaluation failed with pass rate {pass_rate:.0%}"
