import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()

from agent import run_agent


def main():
    if not os.environ.get("GROQ_API_KEY"):
        sys.exit("GROQ_API_KEY is not set. Copy .env.example to .env and add your key.")
    request = " ".join(sys.argv[1:]) or input("Where do you want to go? ")
    answer = asyncio.run(run_agent(request))
    print("\n" + answer)


if __name__ == "__main__":
    main()
