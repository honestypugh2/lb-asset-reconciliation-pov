"""OPTIONAL readout demo: a Foundry agent that answers questions about the RESULTS workbook.

Uses Foundry Agent Service with the Code Interpreter tool over exception-sheet CSVs from one run.
Deterministic results are computed by the Python engine first; the agent only reads and explains them.

GATE: --allow-cloud is required. Report rows also require --allow-row-data; alternatively
--summary-only uploads Summary.csv alone to the explicitly configured project.

    python -m foundry.analyst_agent --run-dir output/<run-id> --question "Which departments have the most discrepancies?"

SDK note: Projects 2.11 agent versions and Responses API were inspected locally;
this demo has not been run against a live project.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from uuid import uuid4

INSTRUCTIONS = (
    "You are an analyst helping the customer's Asset Management team review reconciliation results. "
    "Answer ONLY from the attached CSV files using Code Interpreter; show counts and the filter you used. "
    "Never infer device ownership beyond the review_flag, basis and suggested user id columns. "
    "Last logged-in user is evidence of use, not proof of ownership. If the files cannot answer, say so."
)
SHEETS = ["Summary", "1_User_Assignment", "2_Status", "3_Mismatch", "4_Proposed_Assignments"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--question", required=True)
    ap.add_argument("--summary-only", action="store_true")
    ap.add_argument(
        "--allow-cloud", action="store_true", help="Approve this cloud demo and aggregate upload."
    )
    ap.add_argument(
        "--allow-row-data", action="store_true", help="Explicitly approve uploading report rows."
    )
    a = ap.parse_args()
    if not a.allow_cloud:
        ap.error("Cloud execution requires --allow-cloud.")
    if not a.summary_only and not a.allow_row_data:
        ap.error(
            "Uploading report rows requires --allow-row-data; otherwise select --summary-only."
        )

    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import (
        AutoCodeInterpreterToolParam,
        CodeInterpreterTool,
        ContainerNetworkPolicyDisabledParam,
        PromptAgentDefinition,
        Tool,
    )
    from azure.identity import DefaultAzureCredential

    project = AIProjectClient(
        endpoint=os.environ["AZURE_AI_PROJECT_ENDPOINT"], credential=DefaultAzureCredential()
    )
    names = ["Summary"] if a.summary_only else SHEETS
    paths = [a.run_dir / "csv" / f"{name}.csv" for name in names]
    if any(not path.is_file() for path in paths):
        ap.error("Every selected exported CSV must exist before any upload.")
    from contextlib import ExitStack

    # Register cleanup immediately so partial uploads/version creation do not leak report files.
    with (
        project,
        project.get_openai_client(timeout=120, max_retries=1) as client,
        ExitStack() as cleanup,
    ):
        file_ids: list[str] = []
        for path in paths:
            with path.open("rb") as handle:
                uploaded = client.files.create(file=handle, purpose="assistants")
            file_ids.append(uploaded.id)
            cleanup.callback(client.files.delete, uploaded.id)
        tools: list[Tool] = [
            CodeInterpreterTool(
                container=AutoCodeInterpreterToolParam(
                    file_ids=file_ids,
                    network_policy=ContainerNetworkPolicyDisabledParam(),
                )
            ),
        ]
        agent = project.agents.create_version(
            agent_name=f"asset-recon-analyst-{uuid4().hex[:12]}",
            definition=PromptAgentDefinition(
                model=os.environ["AZURE_AI_MODEL_DEPLOYMENT"],
                instructions=INSTRUCTIONS,
                tools=tools,
            ),
        )
        cleanup.callback(project.agents.delete_version, agent.name, agent.version)
        response = client.responses.create(
            input=a.question,
            extra_body={
                "agent_reference": {
                    "type": "agent_reference",
                    "name": agent.name,
                    "version": agent.version,
                }
            },
        )
        cleanup.callback(client.responses.delete, response.id)
        if response.status != "completed" or not response.output_text:
            raise RuntimeError("Analyst response failed or was incomplete; no readout produced.")
        print(response.output_text)


if __name__ == "__main__":
    main()
