# Using DeepSeek via the gptplus5 proxy

The proxy is **OpenAI-compatible**. Use any OpenAI client and change the base URL.

| | |
|---|---|
| Base URL | `https://api.gptplus5.com/v1` |
| Auth | `Authorization: Bearer $DS_KEY` (key is in the `DS_KEY` env var; never commit it) |
| Endpoints | `POST /chat/completions`, `GET /models` |

## Models (tested 2026-11-18)

| Request this | Served by | Status |
|---|---|---|
| `deepseek-v4-pro` / `deepseek-v4-pro-0813` | `deepseek-v4-pro-0813` | ✅ |
| `deepseek-v4.1-flash` | `deepseek-v4.1-flash-1017` | ✅ |
| `deepseek-v4-flash` / `deepseek-v4-flash-0731` | `deepseek-v4.1-flash-1017` (silently remapped) | ⚠️ |
| `deepseek-chat`, `deepseek-r1`, `deepseek-v3*`, `deepseek-v3.1*`, `deepseek-v3.2*` | — | ❌ 404 `model_not_found` |

`/models` lists models that don't actually work. Rely on the table above, not on the list.

## Quick test (curl)

```bash
curl https://api.gptplus5.com/v1/chat/completions \
  -H "Authorization: Bearer $DS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"deepseek-v4-pro","messages":[{"role":"user","content":"Hello"}],"max_tokens":1024}'
```

## Python (`openai` SDK)

```python
import os
from openai import OpenAI

client = OpenAI(base_url="https://api.gptplus5.com/v1", api_key=os.environ["DS_KEY"])

resp = client.chat.completions.create(
    model="deepseek-v4-pro",
    messages=[{"role": "user", "content": "Translate to Vietnamese: 'Good morning'"}],
    max_tokens=1024,
)
msg = resp.choices[0].message
print(msg.content)                              # final answer
print(getattr(msg, "reasoning_content", None))  # chain of thought
print(resp.model, resp.usage)                   # actual model + token counts
```

### Streaming

```python
stream = client.chat.completions.create(
    model="deepseek-v4-pro",
    messages=[{"role": "user", "content": "Count 1 to 5"}],
    max_tokens=1024,
    stream=True,
    stream_options={"include_usage": True},  # usage arrives in the final chunk
)
for chunk in stream:
    if chunk.choices and chunk.choices[0].delta.content:
        print(chunk.choices[0].delta.content, end="", flush=True)
```

## Gotchas

- **All working models reason.** Reasoning tokens count toward `max_tokens` and are billed (`usage.completion_tokens_details.reasoning_tokens`). If `max_tokens` is too low, `content` may come back empty or truncated. Use ≥ 1024.
- **Check `resp.model`.** The model that answers can differ from the one you requested. Log it with your results so experiments are reproducible.
- **Latency** is about 3–6 s for short prompts. For batch jobs, run requests concurrently (about 6 parallel requests worked fine).
