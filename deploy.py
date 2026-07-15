"""
deploy.py  —  Deploy a Foundry Hosted Agent via Python SDK.

IMPORTANT: Do NOT delete the agent between deployments. The agent's instance_identity
is stable as long as the agent exists — deleting it creates a new identity that
requires re-assigning Cognitive Services roles. Instead, create new versions:
  - Roles are assigned ONCE to the stable instance_identity (see grant-roles below)
  - Each 'python deploy.py' creates a new immutable version with the latest image

Workflow:
  # 1. Build and push a new image (use a version tag, not :latest, so Foundry
  #    detects the change and creates a real new version)
  az acr build --registry acragentfzu5sn \\
    --image greeting-agent:$(Get-Date -Format 'yyyyMMdd-HHmm') \\
    --file Dockerfile .

  # 2. Deploy the new version (update ACR_IMAGE below or pass --image)
  python deploy.py [--image greeting-agent:<tag>]

  # 3. Invoke for testing
  python deploy.py --invoke "hello"

  # One-time role setup (only needed after the FIRST ever deployment, or if
  # you accidentally deleted the agent):
  python deploy.py --grant-roles

Configuration (env var → CLI flag, CLI takes priority):
  FOUNDRY_PROJECT_ENDPOINT  --project-endpoint
  ACR_REGISTRY              --acr-registry
  AGENT_NAME                --agent-name
  FOUNDRY_ACCOUNT_ID        --foundry-account-id
  AZURE_API_BASE            --azure-api-base
  AZURE_API_VERSION         --azure-api-version
  AZURE_DEPLOYMENT_NAME     --azure-deployment-name
"""

import argparse
import os
import time
import sys

# ── Defaults — override via environment variables or CLI flags ────────────────
_DEF_PROJECT_ENDPOINT    = "https://aifoundry9263.services.ai.azure.com/api/projects/agent-project"
_DEF_ACR_REGISTRY        = "acragentfzu5sn.azurecr.io"
_DEF_AGENT_NAME          = "greeting-agent"
_DEF_FOUNDRY_ACCOUNT_ID  = (
    "/subscriptions/3ce66af2-55dc-48a9-8498-d973bda26aa5"
    "/resourceGroups/rg-aifoundry9263"
    "/providers/Microsoft.CognitiveServices/accounts/aifoundry9263"
)
_DEF_AZURE_API_BASE       = "https://aifoundry9263.openai.azure.com/"
_DEF_AZURE_API_VERSION    = "2024-12-01-preview"
_DEF_AZURE_DEPLOYMENT     = "gpt-4.1"


def get_client(project_endpoint: str):
    from azure.ai.projects import AIProjectClient
    from azure.identity import DefaultAzureCredential
    return AIProjectClient(
        endpoint=project_endpoint,
        credential=DefaultAzureCredential(),
        allow_preview=True,
    )


def deploy(image: str, project_endpoint: str, agent_name: str,
           azure_api_base: str, azure_api_version: str, azure_deployment: str):
    from azure.ai.projects.models import (
        HostedAgentDefinition,
        ProtocolVersionRecord,
        AgentEndpointProtocol,
        ContainerConfiguration,
    )

    project = get_client(project_endpoint)
    print(f"Deploying {agent_name} from {image} ...")

    # create_version either creates a new version (if image/config changed)
    # or returns the existing version (if nothing changed) — either way the
    # agent identity stays the same so roles don't need to be re-assigned.
    agent = project.agents.create_version(
        agent_name=agent_name,
        definition=HostedAgentDefinition(
            protocol_versions=[
                ProtocolVersionRecord(protocol=AgentEndpointProtocol.RESPONSES, version="1.0.0")
            ],
            cpu="0.5",
            memory="1Gi",
            container_configuration=ContainerConfiguration(image=image),
            environment_variables={
                "AZURE_API_BASE":        azure_api_base,
                "AZURE_API_VERSION":     azure_api_version,
                "AZURE_DEPLOYMENT_NAME": azure_deployment,
            },
        ),
    )
    print(f"Version: {agent.version}  (polling for active status...)")

    while True:
        info = project.agents.get_version(agent_name=agent_name, agent_version=agent.version)
        status = info.get("status", "unknown")
        print(f"  status: {status}")
        if status == "active":
            iid = info.get("instance_identity", {}).get("principal_id", "?")
            print(f"\nAgent is ready.")
            print(f"Instance identity (stable): {iid}")
            print(f"Endpoint: {project_endpoint}/agents/{agent_name}/endpoint/protocols/openai/responses")
            return iid
        if status == "failed":
            print(f"Provisioning failed: {info.get('error')}")
            sys.exit(1)
        time.sleep(5)


def grant_roles(principal_id: str, project_endpoint: str, agent_name: str, foundry_account_id: str):
    """Assign Cognitive Services roles to the agent's instance identity.

    Only needs to run ONCE per agent lifetime (not per version).
    """
    import subprocess

    if not principal_id:
        project = get_client(project_endpoint)
        v = project.agents.get_version(agent_name=agent_name, agent_version="1")
        principal_id = v["instance_identity"]["principal_id"]

    print(f"Granting roles to {principal_id} on {foundry_account_id} ...")
    for role in ["Cognitive Services OpenAI User", "Cognitive Services User"]:
        result = subprocess.run([
            "az.cmd", "role", "assignment", "create",
            "--assignee-object-id", principal_id,
            "--assignee-principal-type", "ServicePrincipal",
            "--role", role,
            "--scope", foundry_account_id,
            "--query", "roleDefinitionName", "-o", "tsv",
        ], capture_output=True, text=True)
        name = result.stdout.strip() or result.stderr.strip()[:80]
        print(f"  {role}: {name or 'already exists'}")


def invoke(message: str, project_endpoint: str, agent_name: str):
    project = get_client(project_endpoint)
    openai_client = project.get_openai_client(agent_name=agent_name)
    response = openai_client.responses.create(input=message)
    print(response.output_text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Deploy a Foundry Hosted Agent.")

    # ── Identity / targeting ──────────────────────────────────────────────────
    parser.add_argument("--project-endpoint",   metavar="URL",
        default=os.environ.get("FOUNDRY_PROJECT_ENDPOINT", _DEF_PROJECT_ENDPOINT),
        help="Foundry project endpoint URL")
    parser.add_argument("--acr-registry",       metavar="HOST",
        default=os.environ.get("ACR_REGISTRY", _DEF_ACR_REGISTRY),
        help="ACR login server (e.g. myregistry.azurecr.io)")
    parser.add_argument("--agent-name",          metavar="NAME",
        default=os.environ.get("AGENT_NAME", _DEF_AGENT_NAME),
        help="Foundry agent name")
    parser.add_argument("--foundry-account-id",  metavar="RESOURCE_ID",
        default=os.environ.get("FOUNDRY_ACCOUNT_ID", _DEF_FOUNDRY_ACCOUNT_ID),
        help="Full ARM resource ID of the Cognitive Services account (for role assignment)")

    # ── Azure OpenAI settings injected into the container ────────────────────
    parser.add_argument("--azure-api-base",      metavar="URL",
        default=os.environ.get("AZURE_API_BASE", _DEF_AZURE_API_BASE),
        help="Azure OpenAI endpoint passed to the container")
    parser.add_argument("--azure-api-version",   metavar="VER",
        default=os.environ.get("AZURE_API_VERSION", _DEF_AZURE_API_VERSION),
        help="Azure OpenAI API version passed to the container")
    parser.add_argument("--azure-deployment-name", metavar="DEPLOYMENT",
        default=os.environ.get("AZURE_DEPLOYMENT_NAME", _DEF_AZURE_DEPLOYMENT),
        help="Model deployment name passed to the container")

    # ── Actions ───────────────────────────────────────────────────────────────
    parser.add_argument("--image",       metavar="TAG",
        help="ACR image tag to deploy (e.g. greeting-agent:20260714-1200); "
             "bare tags are prefixed with --acr-registry automatically")
    parser.add_argument("--invoke",      metavar="MESSAGE",
        help="Invoke the deployed agent with a message")
    parser.add_argument("--grant-roles", action="store_true",
        help="Assign Cognitive Services roles to the agent (one-time setup)")

    args = parser.parse_args()

    if args.invoke:
        invoke(args.invoke, args.project_endpoint, args.agent_name)
    elif args.grant_roles:
        grant_roles(None, args.project_endpoint, args.agent_name, args.foundry_account_id)
    else:
        # Prefix bare tags (e.g. "greeting-agent:abc") with the registry host
        if args.image and "/" not in args.image:
            image = f"{args.acr_registry}/{args.image}"
        elif args.image:
            image = args.image
        else:
            image = f"{args.acr_registry}/{args.agent_name}:latest"

        instance_id = deploy(
            image=image,
            project_endpoint=args.project_endpoint,
            agent_name=args.agent_name,
            azure_api_base=args.azure_api_base,
            azure_api_version=args.azure_api_version,
            azure_deployment=args.azure_deployment_name,
        )
        print(f"\nIf this is a new agent (first deployment), run:")
        print(f"  python deploy.py --grant-roles")

