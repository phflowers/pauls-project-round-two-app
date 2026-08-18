"""Watchtower dashboard — browse the library and everything it has learned."""

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from watchtower.analyzers.agent import AgentAnalyzer
from watchtower.config import Config
from watchtower.discovery import item_from_url
from watchtower.pipeline import playbook
from watchtower.store import Store
from watchtower.urls import UnsupportedURL

st.set_page_config(page_title="Watchtower", page_icon="🛰️", layout="wide")
st.title("🛰️ Watchtower")
st.caption("Continuously watch, ingest and learn from Instagram reels and YouTube video.")


@st.cache_resource
def get_config(root: str) -> Config:
    return Config.from_env(root=Path(root) if root else None).ensure_dirs()


def load(config: Config) -> dict:
    """Read everything the page needs in one connection."""
    with Store(config.db_path) as store:
        return {
            "stats": store.stats(),
            "items": store.list_items(),
            "lessons": {lesson.key: lesson for lesson in store.list_lessons()},
            "sources": store.list_sources(),
            "playbook": playbook(store),
        }


with st.sidebar:
    st.header("Library")
    root = st.text_input("Library root", value=str(Config.from_env().root))
    config = get_config(root)
    if st.button("Reload", use_container_width=True):
        st.rerun()

    st.divider()
    st.subheader("Track a URL")
    pasted = st.text_area(
        "Reel or video URLs, one per line",
        placeholder="https://www.instagram.com/reel/...\nhttps://youtu.be/...",
        height=110,
    )
    if st.button("Add to library", type="primary", use_container_width=True):
        added, skipped, errors = 0, 0, []
        with Store(config.db_path) as store:
            for line in filter(None, (raw.strip() for raw in pasted.splitlines())):
                try:
                    if store.add_item(item_from_url(line)):
                        added += 1
                    else:
                        skipped += 1
                except UnsupportedURL as exc:
                    errors.append(str(exc))
        st.success(f"{added} added, {skipped} already tracked")
        for error in errors:
            st.warning(error)

data = load(config)
stats, book = data["stats"], data["playbook"]

if not stats["items"]:
    st.info(
        "The library is empty. Add a URL in the sidebar, then run "
        "`python -m watchtower analyze` and hand the work orders to Claude with "
        "`/watch-and-learn`."
    )

columns = st.columns(5)
columns[0].metric("Tracked", stats["items"])
columns[1].metric("Watched", stats["analyses"])
columns[2].metric("Lessons", book["lessons"])
columns[3].metric("Sources", stats["sources"])
columns[4].metric("Queued", len(AgentAnalyzer(config).pending_orders()))

library, patterns, queue, sources = st.tabs(["Library", "Patterns", "Queue", "Sources"])

with library:
    if data["items"]:
        frame = pd.DataFrame(
            [
                {
                    "key": item.key,
                    "platform": item.platform,
                    "status": item.status,
                    "form": item.form,
                    "title": item.title or item.key,
                    "author": item.author,
                    "seconds": item.duration_seconds,
                    "hook": data["lessons"][item.key].hook_type
                    if item.key in data["lessons"]
                    else "",
                    "url": item.url,
                }
                for item in data["items"]
            ]
        )
        chosen_platform = st.multiselect(
            "Platform", sorted(frame["platform"].unique()), default=list(frame["platform"].unique())
        )
        view = frame[frame["platform"].isin(chosen_platform)]
        st.dataframe(
            view,
            use_container_width=True,
            hide_index=True,
            column_config={"url": st.column_config.LinkColumn("url")},
        )

        selected = st.selectbox("Inspect a lesson", [""] + list(view["key"]))
        if selected and selected in data["lessons"]:
            lesson = data["lessons"][selected]
            left, right = st.columns((2, 3))
            with left:
                st.markdown(f"**Hook** — `{lesson.hook_type}`")
                st.write(lesson.hook_text or "_none captured_")
                st.markdown(f"**CTA** — `{lesson.cta_type}`")
                st.write(lesson.cta or "_none captured_")
                st.markdown("**Tactics**")
                st.write(", ".join(lesson.tactics) or "_none detected_")
                st.markdown("**Topics**")
                st.write(", ".join(lesson.topics) or "_none detected_")
            with right:
                st.markdown("**Beat sheet**")
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "#": beat.index,
                                "label": beat.label,
                                "start": beat.start,
                                "seconds": beat.duration,
                                "spoken": beat.spoken,
                                "on-screen": " | ".join(beat.on_screen_text),
                            }
                            for beat in lesson.beats
                        ]
                    ),
                    use_container_width=True,
                    hide_index=True,
                )
            with st.expander("Raw walkthrough"):
                with Store(config.db_path) as store:
                    analysis = store.get_analysis(selected)
                st.markdown(analysis.markdown if analysis else "_no walkthrough recorded_")
        elif selected:
            st.info("This item has not been watched yet.")

with patterns:
    if not book["lessons"]:
        st.info("Nothing distilled yet.")
    else:
        st.caption(
            f"Across {book['lessons']} lesson(s): {book['avg_beats']} beats on average, "
            f"hooks running {book['avg_hook_words']} words."
        )
        for title, mapping in (
            ("Hook archetypes", book["hook_types"]),
            ("Call to action", book["cta_types"]),
            ("Production tactics", book["tactics"]),
            ("Topics", book["topics"]),
        ):
            st.subheader(title)
            if mapping:
                st.dataframe(
                    pd.DataFrame(mapping.items(), columns=["pattern", "videos"]),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.write("_nothing yet_")
        if book["examples"]:
            st.subheader("An example of each hook")
            for hook_type, example in book["examples"].items():
                st.markdown(f"**{hook_type}** — {example}")

with queue:
    orders = AgentAnalyzer(config).pending_orders()
    if not orders:
        st.success("No work orders outstanding.")
    else:
        st.caption(
            "Hand these to a Claude session with `/watch-and-learn` — it holds the "
            "vidIQ tools that can reach Instagram."
        )
        for order in orders:
            target = order.get("key") or order.get("source_id")
            with st.expander(f"{target} → {order['tool']}"):
                st.code(json.dumps(order["arguments"], indent=2), language="json")
                st.caption(order.get("instructions", ""))

with sources:
    if data["sources"]:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "id": source.id,
                        "platform": source.platform,
                        "kind": source.kind,
                        "ref": source.ref,
                        "enabled": source.enabled,
                        "last checked": source.last_checked_at or "never",
                    }
                    for source in data["sources"]
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No sources yet.")
    st.code(
        "python -m watchtower add-source youtube channel @somehandle\n"
        "python -m watchtower add-source instagram handle bradautomates",
        language="bash",
    )
