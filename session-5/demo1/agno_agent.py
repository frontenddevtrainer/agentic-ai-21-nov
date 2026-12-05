"""Use the demo 1 MCP server from an Agno agent.   (needs OPENROUTER_API_KEY)

  python -m demo1_basic.server                                                   # terminal 1: the MCP server
  python -m demo1_basic.agno_agent "Which 3 countries have the highest revenue?"   # terminal 2

Agno connects to the server's URL and turns every MCP tool into an agent tool.
"""
import asyncio
import os
import sys

from agno.agent import Agent
from agno.models.openrouter import OpenRouter
from agno.tools.mcp import MCPTools
from dotenv import load_dotenv

load_dotenv()


URL = os.environ.get("MCP_DEMO1_URL", "http://127.0.0.1:8100/mcp")


def mcp_tools_sales() -> MCPTools:
    return MCPTools(url=URL, transport="streamable-http", timeout_seconds=30)


async def main(question: str) -> None:
    async with mcp_tools_sales() as sales:
        agent = Agent(
            model=OpenRouter(id=os.environ.get("MODEL_NAME", "anthropic/claude-sonnet-5.5")),
            tools=[sales],
            instructions=["Answer from the database only and state which tool results you used."],
            markdown=True,
        )
        await agent.aprint_response(question, stream=True)


if __name__ == "__main__":
    asyncio.run(main(" ".join(sys.argv[1:]) or "Which 3 countries have the highest revenue, and what is the average order value?"))