"""The only file that talks to the language model.

It speaks the OpenAI-style chat format that Groq, Ollama and many others share,
so changing provider means changing .env, not code:

  Groq (default):  GROQ_API_KEY=...            (optional: LLM_MODEL=...)
  Ollama:          LLM_BASE_URL=http://localhost:11434/v1   LLM_MODEL=<model you pulled>
"""
import asyncio
import json
import os

import httpx

DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "openai/gpt-oss-120b"
ATTEMPTS = 3


class LLMError(Exception):
    pass


def _tool_specs(declarations: list) -> list:
    return [{"type": "function", "function": {
                "name": d["name"], "description": d["description"],
                "parameters": d.get("parameters") or {"type": "object", "properties": {}}}}
            for d in declarations]


def parse_turn(message: dict) -> dict:
    """Turn the model's reply into {"text", "reasoning", "calls", "message"}.

    "message" is what we send back next time; it leaves out extra fields
    (like "reasoning") that some servers reject when echoed.
    """
    calls, echo = [], []
    for item in message.get("tool_calls") or []:
        fn = item.get("function") or {}
        call = {"id": item.get("id"), "name": fn.get("name"), "args": {}}
        try:
            args = json.loads(fn.get("arguments") or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments must be an object")
            call["args"] = args
        except ValueError:
            call["error"] = "The tool arguments were not valid JSON."
        calls.append(call)
        echo.append({"id": item.get("id"), "type": "function",
                     "function": {"name": fn.get("name"), "arguments": fn.get("arguments") or "{}"}})
    text = (message.get("content") or "").strip()
    sent = {"role": "assistant", "content": text or None}
    if echo:
        sent["tool_calls"] = echo
    return {"text": text, "reasoning": (message.get("reasoning") or "").strip(),
            "calls": calls, "message": sent}


async def generate(messages: list, tools: list, system: str, tool_choice: str = "auto") -> dict:
    base = os.getenv("LLM_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    key = os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY", "")
    if not key and base == DEFAULT_BASE_URL:
        raise LLMError("GROQ_API_KEY is not set in Backend/.env")

    body = {
        "model": os.getenv("LLM_MODEL", DEFAULT_MODEL),
        "messages": [{"role": "system", "content": system}] + messages,
        "temperature": 0,
    }
    if tools:                                   # no tools at all = a plain chat baseline
        body["tools"], body["tool_choice"] = _tool_specs(tools), tool_choice
    if os.getenv("LLM_REASONING_EFFORT"):          # only some models accept this
        body["reasoning_effort"] = os.getenv("LLM_REASONING_EFFORT")
    headers = {"Authorization": f"Bearer {key}"} if key else {}

    for attempt in range(1, ATTEMPTS + 1):
        resp, problem = None, ""
        body["temperature"] = 0 if attempt == 1 else 0.4    # a retry must not repeat the same mistake
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                resp = await client.post(f"{base}/chat/completions", headers=headers, json=body)
        except httpx.HTTPError as exc:
            problem = type(exc).__name__                    # e.g. ReadTimeout
        else:
            if resp.status_code >= 500:
                problem = f"status {resp.status_code}"
            elif resp.status_code == 400 and "tool_use_failed" in resp.text:
                problem = "the model wrote a malformed tool call"   # worth one more try
        if not problem:
            break
        print(f"[Copilot] LLM attempt {attempt}/{ATTEMPTS} failed: {problem}"
              + (f" | {resp.text[:600]}" if resp is not None else ""))
        if attempt == ATTEMPTS:
            raise LLMError(f"Could not get a reply from the model ({problem}).")
        await asyncio.sleep(2 * attempt)

    if resp.status_code == 429:
        wait = resp.headers.get("retry-after")
        raise LLMError("The model's rate limit was reached. "
                       + (f"Try again in about {wait} seconds." if wait else "Try again shortly."))
    if resp.status_code in (401, 403):
        print(f"[Copilot] LLM {resp.status_code}: {resp.text}")
        raise LLMError("The model provider rejected the API key.")
    if resp.status_code != 200:
        print(f"[Copilot] LLM {resp.status_code}: {resp.text}")
        raise LLMError(f"The model provider returned an error (status {resp.status_code}).")
    try:
        return parse_turn(resp.json()["choices"][0]["message"])
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise LLMError("The model returned an empty answer.") from exc
