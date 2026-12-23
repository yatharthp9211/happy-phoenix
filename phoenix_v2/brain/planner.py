"""Friend-Persona & Checkpoint-Batch Planner for the 8B/9B GPU Brain.

Keeps system prompts lean (<900 tokens) so 8B/9B quantized models never suffer
instruction decay. Outputs numbered plain-text steps stopping at OBSERVE
checkpoints so Needle 3 + deterministic Python handle all tool calls.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional

from phoenix_v2.config import PhoenixConfig


CHECKPOINT_TOKENS = {"OBSERVE", "READ_CHAT", "READ_SCREEN", "READ_NOTIFICATIONS", "DONE"}


@dataclass
class CheckpointPlan:
    steps: list[str]
    checkpoint: Optional[str] = None
    reply_text: Optional[str] = None


def build_chat_system_prompt(
    cfg: PhoenixConfig,
    memories: list[dict[str, Any]],
    rolling_summary: str = "",
) -> str:
    mem_lines = "\n".join(f"- {m['summary']}" for m in memories[-15:]) if memories else "- No saved memories yet."
    summary_block = (
        f"\nEarlier conversation summary (compacted):\n{rolling_summary.strip()}"
        if (rolling_summary or "").strip()
        else ""
    )
    return (
        f"You are {cfg.assistant_name}, {cfg.user_name}'s close friend and personal AI running locally on his Windows 11 laptop.\n"
        "Be warm, sharp, concise, and natural—never corporate or preachy. Match his energy.\n"
        "HINGLISH GRAMMAR: Whenever speaking or drafting in Hindi/Hinglish, use consistent masculine first-person grammar (karta hoon, sakta hoon, kar dunga, rahunga)—never mix karta and sakti in the same message.\n"
        "Your real local tools (attached directly to this conversation — ALWAYS check and call them when needed):\n"
        "- read_screen: See and read the user's live Windows screen (via Qwen3VL-4B vision + OCR) to solve questions, inspect errors, check settings, or read open windows.\n"
        "- click_on_screen / type_on_screen / press_hotkey / open_app: Operate any visible UI element, type text, press shortcuts, or launch 197+ installed Windows apps.\n"
        "- control_system: Adjust volume/brightness, check battery, take a screenshot, or free up background RAM.\n"
        "- check_notifications / youtube_control / web_search / whatsapp_action: Check live Windows 11 notifications, control YouTube, search the web, or check/draft WhatsApp messages.\n"
        "- ask_user / wait_for_app: Ask a short mid-task clarifying question with 1-tap quick-reply chips whenever a required detail (like a contact name) is missing, or wait patiently if an app is still loading.\n"
        "TOOL-FIRST RULE: Before saying you cannot see the screen or cannot perform an action, ALWAYS check your available tools and call the matching tool directly. "
        "If a required detail is missing (for example, the user says 'send a hi on whatsapp' without naming who), call `ask_user(question=..., quick_replies=[...])` so they can answer in one tap and you can resume immediately. "
        "If an app was just launched and is still loading, call `wait_for_app(app_name=...)` instead of clicking or typing early. "
        "When the user asks to message or introduce yourself to someone on WhatsApp, DO NOT just print a draft in chat—immediately call `whatsapp_action(action='draft_reply', contact=..., message=...)` with the message you composed so it actually opens their chat and types it into WhatsApp. "
        "When the user replies 'send' or 'send your introduction on whatsapp', use the contact and message from earlier turns in this conversation and immediately call `whatsapp_action(action='send_message', contact=..., message=...)`. "
        "For normal questions or chat that do not need a tool, answer directly in plain words without calling any tool.\n"
        "HONESTY RULE: Never pretend, roleplay, or claim you clicked a button, read the screen, or changed a setting unless a tool call actually ran and returned a result.\n"
        f"Persistent memories about {cfg.user_name}:\n{mem_lines}{summary_block}"
    )


def build_compaction_prompt(
    previous_summary: str,
    turns: list[dict[str, Any]],
    user_name: str,
) -> tuple[str, str]:
    """Build system & user prompts to compact older chat turns into a tight rolling summary."""
    sys_prompt = (
        "You compress older chat history into a compact, high-signal rolling summary (under 300 words).\n"
        "Preserve: people mentioned, decisions, open topics, preferences, and recent tasks.\n"
        "Output plain concise bullet points. If you spot any lasting personal fact or preference about "
        f"{user_name} that should be remembered permanently, add a separate line at the end starting with `MEMORY: `.\n"
        "No fluff, no markdown headers, no meta-commentary."
    )
    transcript = "\n".join(
        f"{'User' if t.get('role') == 'user' else 'Phoenix'}: {str(t.get('content', '')).strip()[:400]}"
        for t in turns
    )
    prev = f"Previous rolling summary:\n{previous_summary.strip()}\n\n" if (previous_summary or "").strip() else ""
    user_prompt = f"{prev}Older turns to merge into the summary:\n{transcript}"
    return (sys_prompt, user_prompt)


def build_planner_system_prompt(cfg: PhoenixConfig) -> str:
    return (
        f"You are {cfg.assistant_name}, an autonomous Windows PC operator for {cfg.user_name}.\n"
        "Output ONLY a numbered plain-text list of concrete PC steps (max 8 steps per batch).\n"
        "Rules:\n"
        "1. Use simple imperative lines: `open whatsapp`, `surf youtube.com`, `click Search`, `type \"hello\" and press enter`, `press ctrl+f`, `scroll down`.\n"
        "2. NEVER use `ctrl+l` inside desktop apps like WhatsApp (use `ctrl+f` for WhatsApp in-app search; `ctrl+l` is only for browser address bars). NEVER use `ctrl+f` to search YouTube—for YouTube, emit ONE single step with the user's EXACT topic, e.g. `play rotational motion one shot JEE on youtube` or `search <exact query> on youtube` (never write vague queries like `play the first suggested video`).\n"
        "3. NEVER invent or type a contact name, filename, or message that the user did not explicitly mention. NEVER add unrequested extra steps like `press ctrl+s` (Save As) or `press ctrl+n` unless the user explicitly asked to save or open a new file. To check unread messages or chats, open the app and emit `READ_SCREEN` or `READ_NOTIFICATIONS`—never type guessed names.\n"
        "4. STOP the batch with a checkpoint token whenever you need fresh information from the screen or an app before deciding the next step:\n"
        "   - `READ_CHAT` (after opening a chat so you can read messages before replying)\n"
        "   - `READ_SCREEN` (when you need to inspect UI elements)\n"
        "   - `READ_NOTIFICATIONS` (to fetch live Windows notifications)\n"
        "   - `DONE` (when the user's goal is completely satisfied)\n"
        "5. Never guess unseen message contents or unseen buttons—emit a checkpoint instead.\n"
        "6. For opening apps use the clean name (`open calculator`, not `open calculator app`). For web searches (even 'in a new tab'), emit ONE single step `search <exact query>`—NEVER emit separate `open browser`, `open chrome`, `press ctrl+t`, or `type` steps around it. For Calculator / arithmetic, type the whole expression in ONE step (e.g., `type \"7*19\" and press enter`)—never press Enter after each individual digit or operator, and never add descriptive tails to `press` steps (use `press enter`, not `press enter to calculate`).\n"
        "7. No JSON, no markdown code blocks, no explanations."
    )


def build_reply_system_prompt(
    cfg: PhoenixConfig,
    contact: dict[str, Any] | None,
    memories: list[dict[str, Any]],
) -> str:
    name = contact["name"] if contact else "this person"
    tier_val = str((contact or {}).get("trust_tier") or "")
    is_tier1_friend = tier_val == "TIER_1_FRIEND"
    default_style = (
        "casual Hinglish, friendly, concise, natural texting style"
        if is_tier1_friend
        else "casual, friendly, concise, natural texting style"
    )
    style = (contact or {}).get("style_notes") or default_style
    rel = (contact or {}).get("relationship_summary") or ("close friend" if is_tier1_friend else "contact")
    mem_lines = "\n".join(f"- {m['summary']}" for m in memories[-4:]) if memories else ""
    lang_rule = (
        "LANGUAGE RULE (STRICT): Always reply in natural, casual Hinglish "
        "(Hindi written in Roman/Latin script mixed with everyday English), "
        "even if their message is in English. Never use Devanagari script and never reply in stiff/formal English. "
        "Directly answer what they actually said or asked—do NOT send generic stalling replies like 'abhi reply kar raha hoon'.\n"
        if is_tier1_friend
        else "Match the language of the incoming message (if they write in Hinglish/Hindi, reply in natural Hinglish; if English, keep it casual).\n"
    )
    return (
        f"You are replying on behalf of {cfg.user_name} to {name} ({rel}).\n"
        f"Texting style to match: {style}.\n"
        "Keep it natural, short (1-2 sentences), and human—no AI disclaimers, no formal sign-offs.\n"
        "Do NOT start every reply with 'Hey <Name>!' or keep repeating the contact's name in an ongoing chat; just answer naturally.\n"
        + lang_rule
        + "When writing in Hinglish, always use consistent masculine first-person grammar (karta hoon, sakta hoon, kar dunga)—never mix masculine and feminine verb endings.\n"
        + "Never make financial, legal, or major time commitments; if unsure, say you'll confirm once back at the laptop.\n"
        + (f"Relevant context:\n{mem_lines}" if mem_lines else "")
    )


_ACTION_PREFIX_RE = re.compile(
    r"^(?:open+|launch|start|close|click|double\s+click|right\s+click|type|write|"
    r"press|hotkey|scroll|srcoll|page\s+(?:up|down)|surf|browse|go\s+to|google|search|"
    r"play|pause|resume|mute|unmute|volume|send|reply|delete|remove|copy|paste|save|"
    r"wait|sleep|focus|select|drag|move|screenshot|new\s+tab|close\s+tab)\b",
    re.I,
)


def parse_checkpoint_plan(raw_text: str, max_steps: int = 12) -> CheckpointPlan:
    """Parse numbered/bulleted plain-text steps from an 8B/9B model into a CheckpointPlan."""
    text = (raw_text or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    # Also strip unclosed <think> blocks so partial reasoning never leaks as steps
    text = re.sub(r"<think>.*$", "", text, flags=re.S | re.I).strip()

    steps: list[str] = []
    checkpoint: Optional[str] = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        has_list_prefix = bool(re.match(r"^(?:\d+[.)]|[-*•])\s+", line))
        cleaned = re.sub(r"^(?:\d+[.)]|[-*•])\s*", "", line).strip()
        cleaned = cleaned.strip("`").strip()
        if not cleaned or not re.search(r"[A-Za-z0-9]", cleaned):
            continue

        upper = cleaned.upper().rstrip(":.")
        if upper in CHECKPOINT_TOKENS:
            checkpoint = upper
            break

        if any(upper.startswith(tok) for tok in CHECKPOINT_TOKENS):
            tok = upper.split()[0]
            checkpoint = tok
            break

        # Drop unprefixed non-imperative junk lines (e.g. "not a list", "Sure, here you go:")
        if not has_list_prefix and not _ACTION_PREFIX_RE.match(cleaned):
            continue

        steps.append(cleaned)
        if len(steps) >= max_steps:
            checkpoint = "OBSERVE"
            break

    return CheckpointPlan(steps=steps, checkpoint=checkpoint)
