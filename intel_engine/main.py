import os
import sys
import time
from datetime import datetime

from pipeline import DataPipeline
from engine import research_engine
from query_planner import plan_search

# ----------------------------------------------------------------------------
# Terminal presentation layer (pure standard library — no external deps).
# Enables ANSI on Windows via VT processing; degrades gracefully to plain text.
# ----------------------------------------------------------------------------

WIDTH = 78

def _force_utf8():
    """Emit UTF-8 so box-drawing glyphs work; 'replace' guarantees no crash."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _enable_ansi():
    """Turn on ANSI/VT escape handling on Windows terminals. No-op elsewhere."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        # STD_OUTPUT_HANDLE = -11 ; ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        return True
    except Exception:
        return False


_force_utf8()
_ANSI = _enable_ansi()


class C:
    """ANSI color codes (blanked out if the terminal can't render them)."""
    RESET = "\033[0m" if _ANSI else ""
    BOLD = "\033[1m" if _ANSI else ""
    DIM = "\033[2m" if _ANSI else ""
    CYAN = "\033[96m" if _ANSI else ""
    GREEN = "\033[92m" if _ANSI else ""
    YELLOW = "\033[93m" if _ANSI else ""
    BLUE = "\033[94m" if _ANSI else ""
    MAGENTA = "\033[95m" if _ANSI else ""
    GREY = "\033[90m" if _ANSI else ""


def rule(char="─", color=C.GREY):
    print(f"{color}{char * WIDTH}{C.RESET}")


def banner():
    title = "AUTONOMOUS RESEARCH ENGINE"
    subtitle = "Autonomous Information Retrieval & Progressive Analysis  ·  v0.1"
    print()
    print(f"{C.CYAN}╔{'═' * (WIDTH - 2)}╗{C.RESET}")
    print(f"{C.CYAN}║{C.BOLD}{title.center(WIDTH - 2)}{C.RESET}{C.CYAN}║{C.RESET}")
    print(f"{C.CYAN}║{C.DIM}{subtitle.center(WIDTH - 2)}{C.RESET}{C.CYAN}║{C.RESET}")
    print(f"{C.CYAN}╚{'═' * (WIDTH - 2)}╝{C.RESET}")
    print(f"{C.GREY}  Session started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}{C.RESET}")
    print()


def stage(label, detail="", color=C.YELLOW):
    tag = f"{color}▶ {label}{C.RESET}"
    print(f"  {tag}  {C.DIM}{detail}{C.RESET}" if detail else f"  {tag}")


def ok(msg):
    print(f"  {C.GREEN}✔{C.RESET} {msg}")


def kv(key, value):
    print(f"    {C.DIM}{key:<14}{C.RESET}{value}")


def bullet_list(items, color=C.RESET):
    if not items:
        print(f"      {C.GREY}— none identified —{C.RESET}")
        return
    for item in items:
        print(f"      {C.CYAN}•{C.RESET} {color}{item}{C.RESET}")


def render_markdown(text):
    """Very small **bold** / # header -> ANSI renderer for clean terminal output."""
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            heading = stripped.lstrip("#").strip()
            lines.append(f"      {C.BOLD}{C.CYAN}{heading}{C.RESET}")
            continue
        # Convert inline **bold** segments.
        while "**" in line:
            line = line.replace("**", C.BOLD, 1).replace("**", C.RESET, 1)
        lines.append(f"      {line}" if line.strip() else "")
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# Main orchestration
# ----------------------------------------------------------------------------

def main():
    banner()

    rule("═", C.BLUE)
    stage("STAGE 1 · DATA RETRIEVAL", "querying NewsAPI autonomously", C.BLUE)
    stage("STAGE 2 · PREPROCESSING", "dedup · metadata · text cleaning", C.BLUE)
    rule("═", C.BLUE)
    print()

    # Query comes from the command line; a neutral example is used only when
    # none is given. Nothing about the topic is hardcoded.
    query = " ".join(sys.argv[1:]).strip() or "latest India semiconductor policy developments"

    stage("STAGE 0 · QUERY UNDERSTANDING", f'"{query}"', C.BLUE)
    plan = plan_search(query)
    kv("Understood as", plan.intent)
    kv("Searching", " · ".join(plan.search_queries))
    print()

    pipeline = DataPipeline()

    t0 = time.perf_counter()
    articles = pipeline.fetch_news(plan.search_queries, page_size=3)
    fetch_ms = (time.perf_counter() - t0) * 1000

    if not articles:
        print(f"  {C.YELLOW}⚠ No articles retrieved.{C.RESET} "
              f"Check NEWS_API_KEY / network connectivity, then re-run.")
        return

    ok(f"Retrieved & preprocessed {C.BOLD}{len(articles)}{C.RESET} unique articles "
       f"{C.DIM}({fetch_ms:.0f} ms){C.RESET}")
    print()

    for idx, article in enumerate(articles, 1):
        rule("─", C.GREY)
        header = f" ARTICLE {idx}/{len(articles)} "
        print(f"{C.BOLD}{C.MAGENTA}{header}{C.RESET}{C.MAGENTA}{'·' * (WIDTH - len(header))}{C.RESET}")
        kv("Title", f"{C.BOLD}{article.title}{C.RESET}")
        kv("Source", article.source)
        kv("Published", article.published_at)
        print()

        initial_state = {
            "user_query": query,
            "article": article,
            "research_notes": None,
            "final_analysis": None,
        }

        stage("STAGE 3 · INTELLIGENT RESEARCH", "reading between the lines…", C.YELLOW)
        t1 = time.perf_counter()
        try:
            output = research_engine.invoke(initial_state)
        except Exception as exc:
            elapsed = time.perf_counter() - t1
            reason = str(exc)
            hint = ""
            if "RESOURCE_EXHAUSTED" in reason or "429" in reason or "quota" in reason.lower():
                hint = ("Gemini quota exhausted for this model/key. Use a model with "
                        "free-tier quota (e.g. gemini-flash-latest) or enable billing in "
                        "Google AI Studio.")
            elif ("API_KEY_INVALID" in reason or "PERMISSION_DENIED" in reason
                  or "401" in reason or "403" in reason):
                hint = "GOOGLE_API_KEY is invalid or lacks access — check it in the project .env"
            print(f"    {C.YELLOW}⚠ Cognitive engine unavailable for this article "
                  f"({elapsed:.1f}s).{C.RESET}")
            if hint:
                print(f"      {C.DIM}{hint}{C.RESET}")
            print()
            continue
        elapsed = time.perf_counter() - t1

        notes = output["research_notes"]
        if notes is not None:
            print(f"    {C.DIM}Identified Trends{C.RESET}")
            bullet_list(notes.identified_trends)
            print(f"    {C.DIM}Key Institutions{C.RESET}")
            bullet_list(notes.involved_institutions)
            print(f"    {C.DIM}Policy Implications{C.RESET}")
            print(f"      {notes.policy_implications or C.GREY + '— none —' + C.RESET}")
            print(f"    {C.DIM}Hidden Relationships{C.RESET}")
            bullet_list(notes.hidden_relationships)
            print()

        stage("STAGE 4 · STRATEGIC ANALYSIS", f"synthesized in {elapsed:.1f}s", C.GREEN)
        print()
        print(render_markdown(output["final_analysis"]))
        print()

    rule("═", C.BLUE)
    ok(f"{C.BOLD}Autonomous run complete.{C.RESET} "
       f"{C.DIM}{len(articles)} articles processed through the cognitive graph.{C.RESET}")
    rule("═", C.BLUE)
    print()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n{C.YELLOW}Interrupted by user.{C.RESET}")
        sys.exit(130)