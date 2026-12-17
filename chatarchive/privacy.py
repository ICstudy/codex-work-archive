"""Conservative opt-outs and best-effort redaction, not anonymization."""

from __future__ import annotations

import json
import re

from .safeio import Problem

MASK = "〔已遮蔽〕"


class Excluded(Exception):
    """Skip the whole conversation, including any linked continuation."""


NOSAVE = re.compile(
    r"(?im)^\s*(?:请|麻烦)?\s*(?:"
    r"(?:这(?:段|次|条|篇|个|整个)(?:对话|聊天|内容)?|本次(?:对话|聊天)?|以上(?:内容)?|以下(?:内容)?)"
    r"\s*(?:请)?(?:不要|勿|别|不用|不)(?:再)?(?:记住|记录|保存|归档|存档|入库|写入|写进|转存)|"
    r"(?:不要|勿|别|不用)(?:再)?(?:记住|记下|记录|保存|归档|存档|入库|转存)"
    r"(?:这(?:段|次|条|篇|个(?:对话|聊天)|整个(?:对话|聊天))|本次(?:对话|聊天)?|[。！!，,；;\s]|$)|"
    r"(?:不要|勿|别|不用)(?:把|将)(?:这(?:段|次|条|篇|个|整个)(?:对话|聊天|内容)?|本次(?:对话|聊天)?)"
    r"[^\n。！!]{0,20}(?:记录|保存|归档|存档|入库|写入|写进|写到|转存)|"
    r"(?:不要记|别记|不保存|不归档)(?:[。！!，,；;\s]|$)|"
    r"(?:please\s+)?(?:do not|don.t|never)\s+(?:save|archive|record|remember)\s+(?:this|the conversation)\b)"
)
CRED = r"(?:password|passwd|pwd|api[_ -]?key|client[_ -]?secret|secret|(?:access[_ -]?|refresh[_ -]?|auth[_ -]?|session[_ -]?)?token|session[_ -]?id|(?:set-)?cookie|authorization|密码|口令|密钥|令牌|授权码|验证码|恢复码|助记词)"
QA_SECRET = re.compile(
    r"密码|口令|密钥|令牌|授权码|验证码|恢复码|助记词|\b(?:password|token|passphrase|secret|api.?key|code)\b",
    re.I,
)
SENSITIVE = (
    (
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
        MASK,
    ),
    (
        r"(?i)(?:sk-[\w-]{15,}|gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,}|(?:AKIA|ASIA)[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{12,}|eyJ[\w-]{6,}\.[\w-]{6,}\.[\w-]{6,})",
        MASK,
    ),
    (r"(?i)\bbearer[ \t]+[A-Za-z0-9._~+/=-]{6,}", "Bearer " + MASK),
    (
        r"(?i)((?:https?|smb|ftp|ssh|postgresql|mysql)://)[^/\s:@]+:[^\s/@]+@",
        r"\1" + MASK + "@",
    ),
    (
        r"(?i)([?&](?:code|sig|signature|auth|access_token|token|key|ticket|password|oauth_token)=)[^&\s<>]+",
        r"\1" + MASK,
    ),
    (
        r"(?im)^([ \t>]*(?:(?:set-)?cookie|authorization|登录会话)[ \t]*[:：=])[ \t]*.+$",
        r"\1 " + MASK,
    ),
    (
        r"""(?i)("""
        + CRED
        + r""")["'\x60*_ ]{0,5}(?:[:：=]|是|为)[ \t]*(?:"[^"\r\n]*"|'[^'\r\n]*'|\x60[^\x60\r\n]*\x60|[^\s,，。；;"'\x60<>}\]]+)""",
        r"\1 " + MASK,
    ),
    (
        r"(?i)(密码|口令|密钥|验证码|授权码|令牌|password|passwd|api[_ -]?key|token)[ \t]+[A-Za-z0-9@!#$%^&*_+=.?/-]{5,}",
        r"\1 " + MASK,
    ),
    (
        r"(?i)(?:data:(?:image|audio|video|application)/[^\s;,]+;base64,)[A-Za-z0-9+/=]+",
        "〔附件〕",
    ),
    (r"(?<![0-9])1[3-9][0-9]{9}(?![0-9])", "〔手机号已遮蔽〕"),
    (r"(?<![0-9])[1-9]\d{5}(?:19|20)\d{9}[\dXx](?![0-9])", "〔证件号已遮蔽〕"),
)
PATTERNS = [(re.compile(p), v) for p, v in SENSITIVE]
BARE = re.compile(r"""^[A-Za-z0-9~!@#$%^&*()_+=./\\,?{}|:;\x60-]{5,}$""")


def sensitive_answer(text, context=""):
    a = text.strip()
    if QA_SECRET.search(context) and (
        re.search(r"[0-9A-Za-z]{4}", a) or BARE.fullmatch(a)
    ):
        return True
    return bool(
        BARE.fullmatch(a)
        and (
            (
                len(a) >= 7
                and re.search("[a-zA-Z]", a)
                and re.search(r"[\d@#$!%&*]", a)
                and "://" not in a
            )
            or re.fullmatch("[0-9]{6,8}", a)
            or len(a) >= 32
        )
    )


def sanitize(text):
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    for pat, repl in PATTERNS:
        text = pat.sub(repl, text)
    # A transcript must never make automatic requests to a remote image host.
    text = re.sub(
        r"!\[\[[^\]\n]+\]\]|!\[[^\]\n]*\]\([^\n)]*\)", "〔图片或附件引用〕", text
    )
    text = re.sub(
        r"(?i)<(?:img|iframe|video|audio|object|embed|script|source)\b[^>]*>",
        "〔嵌入内容〕",
        text,
    )
    return text


# These forms also apply to prose embedded in a message. Prefer excluding an
# ambiguous thread to retaining a request against its author's wishes.
MORE_OPTOUT = re.compile(
    r"(?:请|这次|本次|这段|本段|本轮|这条|此处|^|[，。！？\s,;；])"
    r"\s*(?:请)?(?:勿|别|不(?:要|用|可|得)?)\s*(?:再|被)?"
    r"(?:记住|记录|保存|归档|存档|入库|写入记忆|写进记忆|转存|记到笔记|记下|寫入記憶|紀錄|記錄|記住|存檔|歸檔|入庫|[记記](?=[，。！？\s,;；!?.]|$)|写[入到进](?:笔记|库)|加入记忆)"
    r"|\b(?:please\s+)?(?:do\s+not|don['’]t|never)\s+"
    r"(?:save|log|store|archive|record|remember|retain)\b"
    r"|(?:别|不要|請勿|请勿|不用|不必)(?:把|将)?(?:这[次条段]|本[轮次段]|此)?"
    r"(?:对话|聊天|消息|内容)?(?:再)?(?:保存|归档|收录|记录|记下|记住|(?:存入|存到|写入|写进|写到|放进)(?:记忆库?|笔记|库里|档案|历史记录))"
    r"|(?:只读|只看)[，、 ]*(?:不记|不存|不要存)"
    r"|\boff the record\b",
    re.I,
)
PRIVATE = [
    (
        re.compile(r"(?i)(?:https?|ftp|ssh|smb|file)://[^\s<>\x60\[\]，。；]+"),
        "〔链接〕",
    ),
    (
        re.compile(
            r"(?i)(?<![a-z0-9._%+-])[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}(?![a-z])"
        ),
        "〔邮箱〕",
    ),
    (
        re.compile(
            r"(?i)(?<![a-z0-9.])(?:[a-z]:[/\\]|[/\\]{2}[^/\\\s]+[/\\]|/(?:Users|home|Volumes|mnt|media|vol\d+|private/var|root)/)[^\s\x60<>’‘“”\"，。；]+"
        ),
        "〔路径〕",
    ),
    (
        re.compile(
            r"(?i)(?<![0-9A-Za-z])(?:localhost|(?:\d{1,3}\.){3}\d{1,3})(?::\d+)?\b"
        ),
        "〔主机〕",
    ),
    (re.compile(r"(?i)\b[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\b"), "〔编号〕"),
    (
        re.compile(
            r"(?im)^\s*(?:export\s+)?[\w.-]*(?:password|secret|access_key|api_key|token)\s*=.+$"
        ),
        MASK,
    ),
]
INTERNAL = (
    "# agents.md",
    "## environment",
    "<environment_context",
    "<permissions",
    "<turn_aborted",
    "<subagent_notification",
    "<collaboration_mode",
    "<user_instructions",
    "<skill>",
    "<system-reminder",
    "<developer_instructions",
    "<app-context",
    "<instructions>",
    "<heartbeat",
    "<automation_update",
    "<system_",
    "<developer_",
    "<permissions_instructions",
    "<current_time_reminder",
    "<environment_details",
    "<local-command-",
)


def scrub(value: str) -> str:
    value = sanitize(value)
    for pattern, repl in PRIVATE:
        value = pattern.sub(repl, value)
    return re.sub(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "", value
    ).strip()


def visible_text(role: str, text: str) -> str:
    if not isinstance(text, str):
        raise Problem("invalid_text")
    text = text.strip()
    if text.casefold().startswith(INTERNAL):
        return ""
    if role == "user":
        if text.startswith("<send_user_message_question_reply>"):
            replies = json.loads(text.split(">", 1)[1].rsplit("</", 1)[0])
            pieces = []
            for item in replies:
                question = str(item.get("question", ""))
                answer = str(item.get("answer", ""))
                if NOSAVE.search(answer) or MORE_OPTOUT.search(answer):
                    raise Excluded()
                if QA_SECRET.search(question) or sensitive_answer(answer, question):
                    answer = MASK
                pieces.append(question + "\n" + answer)
            text = "\n\n".join(pieces)
        if NOSAVE.search(text) or MORE_OPTOUT.search(text):
            raise Excluded()
        if sensitive_answer(text):
            return MASK
    else:
        text = re.sub(r"(?is)<oai-mem-citation>.*?(?:</oai-mem-citation>|\Z)", "", text)
    return scrub(text)
