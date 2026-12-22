"""Bounded retries for transient AI failures and malformed responses."""

import json
import time

from groq import APIConnectionError


def parse_with_retries(client, instruction, description, attempts=3):
    for attempt in range(attempts):
        try:
            completion = client.chat.completions.create(
                model="openai/gpt-oss-120b",
                messages=[
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": description},
                ],
                response_format={"type": "json_object"},
                temperature=0.2,
            )
            data = json.loads(completion.choices[0].message.content)
            if not isinstance(data, dict) or not (
                isinstance(data.get("prettified_description"), str)
                and data["prettified_description"].strip()
                and isinstance(data.get("summary"), str)
                and isinstance(data.get("tags"), list)
                and all(isinstance(tag, str) for tag in data["tags"])
            ):
                raise ValueError("Incomplete AI response")
            return data
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            retryable = (
                isinstance(exc, (APIConnectionError, ValueError))
                or status in (408, 409, 429)
                or (isinstance(status, int) and status >= 500)
            )
            if not retryable or attempt == attempts - 1:
                raise
            delay = min(60, (15 if status == 429 else 2) * 2 ** attempt)
            response = getattr(exc, "response", None)
            if response is not None:
                try:
                    delay = min(60, max(delay, float(response.headers.get("retry-after", 0))))
                except (TypeError, ValueError):
                    pass
            print(f"AI request failed, retrying in {delay}s: {exc}")
            time.sleep(delay)
    raise ValueError("attempts must be positive")
