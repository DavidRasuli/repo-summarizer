import os
import re
import json
from openai import OpenAI

MODEL = "meta-llama/Llama-3.3-70B-Instruct"

SYSTEM_PROMPT = """You are a senior software engineer analyzing GitHub repositories.
Your task is to produce accurate, concise, and structured summaries of projects
based on their file structure and key file contents.
Always respond with valid JSON only — no markdown, no explanation outside the JSON."""


def build_user_prompt(structure: str, files: dict[str, str]) -> str:
    """Build the user prompt from structure tree and file contents."""
    files_section = ""
    for path, content in files.items():
        files_section += f"\n---\n### {path}\n```\n{content}\n```\n"

    return f"""Analyze the following GitHub repository and return a structured summary.

## Repository Structure
```
{structure}
```

## Key File Contents
{files_section}

## Your Task
Respond with a JSON object containing exactly these three fields:

{{
  "summary": "A clear, human-readable description of what this project does, its purpose, and its main features. 2-4 sentences.",
  "technologies": ["list", "of", "main", "technologies", "languages", "frameworks", "and", "tools"],
  "structure": "A brief description of how the project is organized, its main components and their roles. 2-3 sentences."
}}

Respond with valid JSON only. No markdown, no explanation outside the JSON."""


def get_client() -> OpenAI:
    api_key = os.getenv("NEBIUS_API_KEY")
    if not api_key:
        raise RuntimeError("NEBIUS_API_KEY environment variable not set")
    return OpenAI(
        base_url="https://api.tokenfactory.nebius.com/v1/",
        api_key=api_key
    )


def call_llm(structure: str, files: dict[str, str]) -> dict:
    """Call Nebius API via OpenAI client and return parsed response."""
    client = get_client()

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": build_user_prompt(structure, files)}
            ]}
        ],
        temperature=0.2,
        max_tokens=1024,
    )

    content = response.choices[0].message.content.strip()

    try:
        return json.loads(content)
    except json.JSONDecodeError:
        # LLM sometimes wraps JSON in markdown code blocks despite instructions
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if match:
            return json.loads(match.group())
        raise RuntimeError(f"Failed to parse LLM response as JSON: {content}")