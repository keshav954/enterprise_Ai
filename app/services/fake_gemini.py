"""
Fake Gemini test double for testing and CI without external API dependencies.
Refused when ENV=production.
"""
import inspect
import json
from typing import Any, Dict, List, Optional, get_origin

from app.config.settings import DEFAULT_GEMINI_FALLBACK_MODELS, DEFAULT_GEMINI_MODEL


class FakeFunctionCall:
    def __init__(self, name: str, args: Optional[Dict[str, Any]] = None):
        self.name = name
        self.args = args or {}


class FakeResponse:
    def __init__(self, text: Optional[str] = None, function_calls: Optional[List[FakeFunctionCall]] = None):
        self.text = text or ""
        self.function_calls = function_calls or []


def _coerce_arg_value(raw_val: str, param_annotation: Any) -> Any:
    """Coerce string argument value to target parameter type from tool signature."""
    if param_annotation is int:
        try:
            return int(raw_val)
        except ValueError:
            return raw_val
    if param_annotation is float:
        try:
            return float(raw_val)
        except ValueError:
            return raw_val
    if param_annotation is bool:
        lowered = raw_val.lower()
        if lowered in ("true", "1", "yes"):
            return True
        if lowered in ("false", "0", "no"):
            return False
    origin = get_origin(param_annotation)
    if origin is list:
        try:
            parsed = json.loads(raw_val)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            return [item.strip() for item in raw_val.split(",") if item.strip()]
    return raw_val


class FakeChat:
    def __init__(self, model: str, history: Optional[List[Any]] = None, config: Optional[Any] = None):
        self.model = model
        self.history = list(history or [])
        self.config = config

    def send_message(self, message_or_parts: Any) -> FakeResponse:
        # If passed a list of function responses from tool execution
        if isinstance(message_or_parts, list):
            results = []
            for item in message_or_parts:
                fn_res = getattr(item, "function_response", None)
                if fn_res:
                    name = getattr(fn_res, "name", "tool")
                    resp = getattr(fn_res, "response", {})
                    snippet = str(resp.get("result", ""))[:200]
                    results.append(f"{name}: {snippet}")
            reply = f"[Fake Model] Tool execution finished. Observed results: {'; '.join(results)}"
            self.history.append({"role": "user", "parts": message_or_parts})
            self.history.append({"role": "model", "text": reply})
            return FakeResponse(text=reply)

        text_msg = str(message_or_parts)
        self.history.append({"role": "user", "text": text_msg})

        # Trigger simulated quota error for testing error handling
        if "trigger_quota_error" in text_msg:
            raise Exception("RESOURCE_EXHAUSTED 429 quota exceeded for model")

        # Trigger scripted tool execution
        # Format: call_tool:<tool_name> or call_tool:<tool_name>:{...} or call_tool:<tool_name>:<k1>=<v1>,<k2>=<v2>
        if text_msg.startswith("call_tool:"):
            body = text_msg[len("call_tool:"):].strip()
            if ":" in body:
                tool_name, raw_args = body.split(":", 1)
                tool_name = tool_name.strip()
                raw_args = raw_args.strip()
                args: Dict[str, Any] = {}
                if raw_args.startswith("{"):
                    try:
                        parsed = json.loads(raw_args)
                        if isinstance(parsed, dict):
                            args = parsed
                    except Exception:
                        args = {}
                if not args:
                    from app.tools.company_tools import TOOLS

                    tool_lookup = {t.__name__: t for t in TOOLS}
                    sig_params = inspect.signature(tool_lookup[tool_name]).parameters if tool_name in tool_lookup else {}
                    for pair in raw_args.split(","):
                        if "=" in pair:
                            k, v = pair.split("=", 1)
                            key = k.strip()
                            val = v.strip()
                            param = sig_params.get(key)
                            args[key] = _coerce_arg_value(val, param.annotation) if param else val
            else:
                tool_name = body
                args = {}

            return FakeResponse(
                text="",
                function_calls=[FakeFunctionCall(name=tool_name, args=args)],
            )

        # Standard simulated response
        reply = (
            f"[Fake Gemini Double - Model: {self.model}] Received message: {text_msg}\n\n"
            "ℹ️ **Offline Test Mode (`GEMINI_FAKE=1`):**\n"
            "The server is running with the offline test double because no active Google Gemini API key was connected.\n\n"
            "**To activate live AI responses & tool executions:**\n"
            "1. Open your `.env` file.\n"
            "2. Paste your API key from [Google AI Studio](https://aistudio.google.com/):\n"
            "   `GEMINI_API_KEY=AIzaSy...`\n"
            "3. Set `GEMINI_FAKE=0`\n"
            "4. Restart the server (`python run.py`)."
        )
        self.history.append({"role": "model", "text": reply})
        return FakeResponse(text=reply)


class FakeChats:
    def create(self, model: str, history: Optional[List[Any]] = None, config: Optional[Any] = None) -> FakeChat:
        return FakeChat(model=model, history=history, config=config)


class FakeModel:
    def __init__(self, name: str):
        self.name = name


class FakeModels:
    def list(self):
        names = [
            f"models/{DEFAULT_GEMINI_MODEL}",
            "models/gemini-3.5-flash-lite",
            "models/gemini-2.5-flash",
            "models/gemini-2.5-flash-lite",
        ]
        for m in DEFAULT_GEMINI_FALLBACK_MODELS.split(","):
            clean = m.strip().removeprefix("models/")
            if clean and f"models/{clean}" not in names:
                names.append(f"models/{clean}")
        return [FakeModel(n) for n in dict.fromkeys(names)]


class FakeGenaiClient:
    def __init__(self):
        self.chats = FakeChats()
        self.models = FakeModels()

