import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()

from agent import run_agent
from plan import render_plan


def main():
    if not os.environ.get("GROQ_API_KEY"):
        sys.exit("GROQ_API_KEY is not set. Copy .env.example to .env and add your key.")
    request = " ".join(sys.argv[1:]) or input("Where do you want to go? ")
    render_plan(asyncio.run(run_agent(request)))


if __name__ == "__main__":
    main()
