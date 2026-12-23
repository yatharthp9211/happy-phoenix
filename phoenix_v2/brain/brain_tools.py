"""OpenAI-compatible local tool registry for Phoenix v2's main 8B brain.

Gives the main brain direct access to Phoenix's real local drivers (vision/screen reading,
UI clicking/typing, hotkeys, app launching, system controls, notifications, YouTube, web
search, and WhatsApp) so it can inspect its available tools and invoke them whenever needed
instead of denying a request.
"""

from __future__ import annotations

from typing import Any


TOOL_LABELS: dict[str, str] = {
    "read_screen": "Reading your screen...",
    "click_on_screen": "Clicking on screen...",
    "type_on_screen": "Typing on screen...",
    "press_hotkey": "Pressing shortcut...",
    "open_app": "Opening app...",
    "control_system": "Adjusting system...",
    "check_notifications": "Checking notifications...",
    "youtube_control": "Controlling YouTube...",
    "spotify_control": "Controlling Spotify...",
    "web_search": "Searching the web...",
    "whatsapp_action": "Checking WhatsApp...",
    "ask_user": "Waiting for your reply...",
    "wait_for_app": "Waiting for app to load...",
    "study_timer": "Updating study timer...",
    "manage_todo": "Updating your to-do list...",
    "study_qa": "Preparing lecture Q&A...",
    "study_stats": "Checking study stats...",
}


BRAIN_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_screen",
            "description": (
                "Capture and read the user's current Windows screen using Phoenix's local vision "
                "model (Qwen3VL-4B) and OCR. Call this whenever the user asks about, wants you to "
                "solve, explain, inspect, or check anything visible on their screen (questions, "
                "math/physics/chemistry problems, code errors, settings toggles, articles, or open windows)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "What to look for or answer from the current screen.",
                    }
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_on_screen",
            "description": (
                "Click a visible UI element, button, link, tab, toggle, or switch on the user's "
                "current screen using UI Automation, OCR, and Set-of-Mark vision."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Visible label or description of the UI element to click.",
                    }
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_on_screen",
            "description": "Type text into the active input field or a named textbox on screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "Exact text to type.",
                    },
                    "target": {
                        "type": "string",
                        "description": "Optional target textbox label to focus first.",
                    },
                    "press_enter": {
                        "type": "boolean",
                        "description": "Whether to press Enter after typing.",
                    },
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_hotkey",
            "description": (
                "Press a Windows keyboard shortcut or single key (e.g. 'win+ctrl+s', 'ctrl+c', "
                "'alt+tab', 'enter', 'esc')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {
                        "type": "string",
                        "description": "Shortcut combo joined by '+' (e.g. 'win+ctrl+s').",
                    }
                },
                "required": ["keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": (
                "Launch any installed Windows application by name (e.g. 'notepad', 'calculator', "
                "'settings', 'chrome', 'spotify', 'whatsapp', 'vscode', 'file explorer')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Name of the Windows app to open.",
                    }
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_system",
            "description": (
                "Control Windows hardware/system utilities: volume, brightness, battery status, "
                "taking a screenshot, or freeing up background RAM."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "volume_set",
                            "volume_up",
                            "volume_down",
                            "mute",
                            "brightness_set",
                            "battery_status",
                            "screenshot",
                            "trim_ram",
                        ],
                        "description": "The system action to perform.",
                    },
                    "value": {
                        "type": "integer",
                        "description": "Optional percentage (0-100) for volume_set or brightness_set.",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_notifications",
            "description": "Read recent Windows 11 notifications (WhatsApp, Discord, Email, etc.).",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "youtube_control",
            "description": "Search, play, pause, resume, skip ad, mute, or control YouTube.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["search", "play", "pause", "resume", "skip_ad", "next", "previous", "mute", "fullscreen", "open"],
                        "description": "YouTube action to perform.",
                    },
                    "query": {
                        "type": "string",
                        "description": "Search query or video name (for search/play).",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spotify_control",
            "description": (
                "Control Spotify desktop: search or play a song/artist/playlist using Ctrl+L in Spotify, "
                "or pause, resume, skip to next, or go to previous track."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play", "search", "pause", "resume", "next", "previous"],
                        "description": "Spotify action to perform.",
                    },
                    "query": {
                        "type": "string",
                        "description": "Song, artist, or playlist name (for play/search).",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web in the user's browser for live or up-to-date information.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query.",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "whatsapp_action",
            "description": (
                "Operate WhatsApp directly: check unread chats, read a contact's chat, open a "
                "contact's chat and type a drafted message into WhatsApp (with an Approval card), "
                "or send a confirmed message. When the user asks to message or introduce yourself "
                "to someone on WhatsApp, compose the message yourself and call draft_reply "
                "immediately—do NOT ask the user for the exact wording first. If the user says "
                "'send' after a draft, call send_message."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["check_unread", "read_chat", "draft_reply", "send_message"],
                        "description": "WhatsApp operation.",
                    },
                    "contact": {
                        "type": "string",
                        "description": "Contact name (required for read_chat, draft_reply, or send_message).",
                    },
                    "message": {
                        "type": "string",
                        "description": "Full message text to type/send (for draft_reply or send_message).",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user",
            "description": (
                "Pause mid-task and ask the user a short clarifying question when a required detail "
                "is missing (such as a contact name, which app to use, or confirmation). Provide "
                "2-4 short clickable quick_replies when helpful so the user can answer in one tap."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "Short, direct question to ask the user.",
                    },
                    "quick_replies": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional 2-4 concise 1-tap quick-reply chip labels.",
                    },
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait_for_app",
            "description": (
                "Wait patiently for a launching or slow-loading Windows app (e.g. WhatsApp, "
                "Snapchat, Chrome, VS Code) to finish loading and take foreground focus before "
                "clicking or typing inside it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Name of the app window to wait for.",
                    },
                    "timeout_sec": {
                        "type": "integer",
                        "description": "Maximum seconds to wait (default 8, max 15).",
                    },
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "study_timer",
            "description": (
                "Start, pause, resume, stop, or check the user's study timer and focus guard. "
                "While active, Phoenix warns if the user switches away from study tabs or opens coding apps."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["start", "pause", "resume", "stop", "status"],
                        "description": "Timer action to perform.",
                    },
                    "subject": {
                        "type": "string",
                        "description": "Optional subject name (e.g. 'Physics', 'Organic Chemistry', 'Maths').",
                    },
                    "topic": {
                        "type": "string",
                        "description": "Optional lecture or chapter topic.",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_todo",
            "description": "Add, list, complete, uncomplete, or delete items on the user's study to-do list.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["add", "list", "complete", "uncomplete", "delete"],
                        "description": "To-do operation.",
                    },
                    "title": {
                        "type": "string",
                        "description": "Task title (for add, or to match a task when completing/deleting).",
                    },
                    "subject": {
                        "type": "string",
                        "description": "Optional subject tag (e.g. 'Physics', 'Chemistry', 'Maths').",
                    },
                    "todo_id": {
                        "type": "integer",
                        "description": "Optional numeric ID of the to-do item.",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "study_qa",
            "description": (
                "Start a post-lecture Q&A quiz on the current or specified study topic. "
                "Can either open Gemini and ask Gemini to quiz the user, or return a structured quiz prompt for Phoenix chat."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": "Lecture or chapter topic (defaults to latest watched lecture if omitted).",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["phoenix", "gemini"],
                        "description": "Whether to quiz inside Phoenix chat or open Gemini and send the Q&A prompt.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "study_stats",
            "description": (
                "Check today's study timer totals, lecture vs. non-lecture wasted video time, "
                "or update break/water reminder alarm intervals."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["today", "videos", "set_alarms", "mark_video"],
                        "description": "What to inspect or update.",
                    },
                    "study_block_min": {
                        "type": "integer",
                        "description": "Minutes of focused study before a break reminder.",
                    },
                    "break_min": {
                        "type": "integer",
                        "description": "Break duration in minutes.",
                    },
                    "water_interval_min": {
                        "type": "integer",
                        "description": "Minutes between hydration reminders.",
                    },
                    "category": {
                        "type": "string",
                        "enum": ["lecture", "distraction"],
                        "description": "Category override for mark_video.",
                    },
                },
                "required": ["kind"],
            },
        },
    },
]
