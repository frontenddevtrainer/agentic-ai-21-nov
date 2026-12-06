"""Use the secured MCP server from an Agno agent, as a chosen user.   (needs OPENROUTER_API_KEY)

  python -m demo2_auth_roles.server                                   # terminal 1
  python -m demo2_auth_roles.agno_agent --as bob "Show me customer 3"        # terminal 2
  python -m demo2_auth_roles.agno_agent --as alice "Show me customer 3"      # denied, and the agent says why
  python -m demo2_auth_roles.agno_agent --token "$(python -m demo2_auth_roles.issue_token carol)" "..."

The agent only ever holds the token; the server decides what that token may do.
"""
import argparse
import asyncio
import os

from agno.agent import Agent
from agno.models.openrouter import OpenRouter
from agno.tools.mcp import MCPTools
from dotenv import load_dotenv

from demo2_auth_roles.auth import USERS, issue_token

load_dotenv()
URL = os.environ.get("MCP_URL", "http://127.0.0.1:8000/mcp")


def mcp_tools(token: str) -> MCPTools:
    return MCPTools(url=URL, transport="streamable-http", headers={"Authorization": f"Bearer {token}"}, timeout_seconds=30)


async def main(question: str, token: str) -> None:
    async with mcp_tools(token) as sales:
        agent = Agent(
            model=OpenRouter(id=os.environ.get("MODEL_NAME", "anthropic/claude-sonnet-4.5")),
            tools=[sales],
            instructions=["Call whoami first. If a tool is denied, explain which role is needed; do not try to work around it."],
            markdown=True,
        )
        await agent.aprint_response(question, stream=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--as", dest="user", choices=sorted(USERS), help="mint a token for a demo user (alice=viewer, bob=analyst, carol=admin)")
    ap.add_argument("--token", help="use an existing token instead")
    a = ap.parse_args()
    tok = a.token or issue_token(a.user or "alice", USERS[a.user or "alice"])
    asyncio.run(main(" ".join(a.question) or "Who am I? Then show customer 3 and the top 3 countries by revenue.", tok))
