import base64
import hashlib
import html
import importlib
import os
import sys
import time
from datetime import datetime
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv
from groq import Groq
from streamlit_webrtc import WebRtcMode, webrtc_streamer

load_dotenv()

for _mod_name, _req_attr in (
    ("services.config.workout_config", "WEEKLY_FULL_BODY_PLAN"),
    ("services.persistence.exercise_repository", "get_weekly_exercise_progress"),
    ("services.state.session_defaults", "reset_workout_session"),
    ("services.auth.login_wall", "logout_user"),
):
    _loaded = sys.modules.get(_mod_name)
    if _loaded is not None and not hasattr(_loaded, _req_attr):
        importlib.reload(_loaded)

from services.auth.login_wall import logout_user, render_login_wall
from services.coaching.llm import LLMCoach
from services.coaching.tts import TextToSpeech
from services.coaching.voice_pipeline import VoicePipeline
from services.config.workout_config import (
    EXERCISE_OPTIONS,
    RTC_CONFIGURATION,
    WEEKLY_FULL_BODY_PLAN,
)
from services.persistence.exercise_repository import (
    add_exercise,
    get_user_summary,
    get_users_exercises,
    get_weekly_exercise_progress,
    init_db,
)
from services.state.session_defaults import initial_session_defaults, reset_workout_session
from services.tracking.metrics import sync_metrics_update
from services.ui.style_loader import inject_local_font, inject_webrtc_styles, load_css
from services.vision.exercise_video_processor import VideoProcessorClass

_EXERCISE_GUIDE = [
    ("Squats", "Squats", 3, 12, "Tracks knee angle, squat depth (GOOD DEPTH vs TOO HIGH), and back posture."),
    ("Push-Ups", "Push-ups", 3, 10, "Monitors elbow flexion, body alignment, and hip sag / pike form cues."),
    ("Biceps Curls", "Biceps Curls (Dumbbell)", 3, 12, "Measures elbow curl range, shoulder drift, and torso swing control."),
    ("Shoulder Press", "Shoulder Press", 3, 10, "Checks overhead arm extension and lower-back arch stability."),
    ("Lunges", "Lunges", 3, 10, "Evaluates front knee flexion, torso uprightness, and balance."),
]


def _status_pill(label: str, value: str):
    good_values = {"GOOD DEPTH", "STANDING", "GOOD ALIGNMENT", "NEUTRAL", "NO SWING", "FULL EXTENSION", "Good Form", "NORMAL", "STABLE", "ALIGNED", "BALANCED", "GOOD"}
    bad_values = {"TOO HIGH", "POOR ALIGNMENT", "HIPS SAGGING", "HIPS PIKED", "EXCESSIVE ARCH", "Poor Form", "SAGGING", "PIKED UP", "SWINGING", "ELBOW DRIFTING", "Excessive Arch", "OFF BALANCE"}
    if value in good_values:
        cls = "status-pill-success"
    elif value in bad_values:
        cls = "status-pill-error"
    elif value in ("N/A", "", None):
        cls = ""
    else:
        cls = "status-pill-warning"
    st.markdown(
        f"<div class='status-pill {cls}' style='margin-top: 6px;'>"
        f"<span class='pulse-dot'></span> {label}: {value or 'N/A'}</div>",
        unsafe_allow_html=True,
    )


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}h {mins}m"
    if mins > 0:
        return f"{mins}m {secs}s"
    return f"{secs}s"


def _start_workout_session(exercise_name: str, sets: int, reps: int):
    reset_workout_session()
    st.session_state.exercise_type = exercise_name
    st.session_state.target_sets = int(sets)
    st.session_state.reps_per_set = int(reps)
    st.session_state.workout_started = True
    st.session_state.set_cycle_started_at = time.time()

    if st.session_state.get("voice_pipeline"):
        result = st.session_state.voice_pipeline.process_event(
            event="workout_started",
            exercise=exercise_name,
            metrics={},
        )
        if result:
            st.session_state.audio_to_play, st.session_state.coach_feedback = result

    st.rerun()


def _coach_panel():
    audio = st.session_state.get("audio_to_play")
    if audio:
        clip = hashlib.md5(audio).hexdigest() + str(st.session_state.voice_pipeline.last_spoken_at)
        data = base64.b64encode(audio).decode()
        components.html(
            f"<script>const p=window.parent;if(p.__clip!=='{clip}'){{p.__clip='{clip}';"
            f"if(p.__audio)p.__audio.pause();p.__audio=new p.Audio('data:audio/mp3;base64,{data}');p.__audio.play();}}</script>",
            height=0,
        )
    feedback = st.session_state.get("coach_feedback")
    if feedback:
        st.markdown(
            f"<div class='ai-coach-card'><strong>Coach</strong>{html.escape(feedback)}</div>",
            unsafe_allow_html=True,
        )


@st.fragment(run_every="1s")
def live_metrics_hud(context):
    if context and hasattr(context, "state") and context.state.playing:
        sync_metrics_update(context)
    _coach_panel()
    if st.session_state.get("workout_completed"):
        st.success("Target reached. Press End workout to finish.")

    exercise = st.session_state.get("exercise_type", "Squats")
    total_reps = st.session_state.get("reps", 0)
    current_set_reps = st.session_state.get("current_set_reps", 0)
    reps_per_set = st.session_state.get("reps_per_set", 10)
    sets_completed = st.session_state.get("sets_completed", 0)
    target_sets = st.session_state.get("target_sets", 3)

    pct_completed = min(1.0, sets_completed / target_sets) if target_sets > 0 else 0.0

    with st.container(border=True):
        st.markdown("#### Live Workout Progress")
        st.markdown(
            f"""
            <div class="progress-bar-container">
                <div class="progress-bar-fill" style="width: {int(pct_completed * 100)}%;"></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        c1, c2, c3 = st.columns(3)
        c1.metric("Total Reps", f"{total_reps}")
        c2.metric("Set Reps", f"{current_set_reps} / {reps_per_set}")
        c3.metric("Sets Done", f"{sets_completed} / {target_sets}")

    with st.container(border=True):
        st.markdown("#### Live Form Cues")
        if exercise == "Squats":
            f1, f2 = st.columns(2)
            f1.metric("Knee Angle", f"{st.session_state.get('knee_angle', 0)}°")
            f2.metric("Back Angle", f"{st.session_state.get('back_angle', 0)}°")
            _status_pill("Depth", st.session_state.get("depth_status", "N/A"))

        elif exercise == "Push-ups":
            st.metric("Elbow Angle", f"{st.session_state.get('elbow_angle', 0)}°")
            _status_pill("Alignment", st.session_state.get("body_alignment", "N/A"))
            _status_pill("Hip Position", st.session_state.get("hip_status", "N/A"))

        elif "Biceps" in str(exercise):
            st.metric("Elbow Angle", f"{st.session_state.get('elbow_angle', 0)}°")
            _status_pill("Shoulder", st.session_state.get("shoulder_status", "N/A"))
            _status_pill("Swing", st.session_state.get("swing_status", "N/A"))

        elif exercise == "Shoulder Press":
            st.metric("Elbow Angle", f"{st.session_state.get('elbow_angle', 0)}°")
            _status_pill("Extension", st.session_state.get("extension_status", "N/A"))
            _status_pill("Back Arch", st.session_state.get("back_arch_status", "N/A"))

        elif exercise == "Lunges":
            f1, f2 = st.columns(2)
            f1.metric("Front Knee", f"{st.session_state.get('front_knee_angle', 0)}°")
            f2.metric("Torso Angle", f"{st.session_state.get('torso_angle', 0)}°")
            _status_pill("Balance", st.session_state.get("balance_status", "N/A"))


def _render_sidebar():
    workout_started = st.session_state.get("workout_started", False)
    username = st.session_state.get("username") or "athlete"
    full_name = st.session_state.get("full_name") or username

    with st.sidebar:
        st.markdown("### Apna AI Coach")
        st.markdown(
            f"""
            <div class="user-profile-card">
                <div class="user-profile-name">{html.escape(full_name)}</div>
                <div class="user-profile-handle">@{html.escape(username)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button("Sign Out", width="stretch", key="logout_button"):
            logout_user()
            st.rerun()

        st.divider()
        st.markdown("#### Custom Workout")

        if not workout_started:
            plan_exercise = st.selectbox("Exercise", options=EXERCISE_OPTIONS, key="plan_exercise")
            plan_sets = st.number_input("Sets", min_value=1, max_value=50, value=3, key="plan_sets", step=1)
            plan_reps = st.number_input("Reps per Set", min_value=1, max_value=50, value=10, key="plan_reps", step=1)

            st.markdown("")
            if st.button("Start Workout ", width="stretch", key="start_session_button"):
                _start_workout_session(plan_exercise, int(plan_sets), int(plan_reps))
        else:
            exercise = st.session_state.get("exercise_type")
            sets = st.session_state.get("target_sets")
            reps = st.session_state.get("reps_per_set")

            st.info(f"**{exercise}**\n\nTarget: **{sets} Sets** / **{reps} Reps**")

            if st.button("End Workout ", key="end_session_button", width="stretch"):
                user_id = st.session_state.get("user_id")
                total_reps = st.session_state.get("reps", 0)
                sets_completed = st.session_state.get("sets_completed", 0)
                last_saved_reps = st.session_state.get("last_saved_reps", 0)
                last_saved_sets = st.session_state.get("last_saved_sets_completed", 0)
                started_at = st.session_state.get("set_cycle_started_at", time.time())
                time_taken = max(0, int(time.time() - started_at))

                unsaved_reps = max(0, total_reps - last_saved_reps)
                unsaved_sets = max(0, sets_completed - last_saved_sets)
                if exercise and unsaved_reps > 0:
                    if unsaved_sets == 0 and last_saved_sets == 0:
                        unsaved_sets = 1
                    add_exercise(user_id, exercise, unsaved_reps, unsaved_sets, time_taken)

                closing_result = None
                if st.session_state.voice_pipeline:
                    closing_result = st.session_state.voice_pipeline.process_event(
                        event="workout_completed",
                        exercise=exercise,
                        metrics={},
                    )

                reset_workout_session()
                st.session_state.workout_started = False
                if closing_result:
                    st.session_state.audio_to_play, st.session_state.coach_feedback = closing_result

                st.rerun()


def _render_kpi_strip(user_id):
    summary = get_user_summary(user_id)
    k1, k2, k3, k4 = st.columns(4, gap="medium")
    k1.markdown(
        f"<div class='kpi-card'><div class='kpi-label'>Exercise days logged</div>"
        f"<div class='kpi-value'>{summary['sessions']}</div></div>",
        unsafe_allow_html=True,
    )
    k2.markdown(
        f"<div class='kpi-card'><div class='kpi-label'>Total Reps</div>"
        f"<div class='kpi-value'>{summary['total_reps']}</div></div>",
        unsafe_allow_html=True,
    )
    k3.markdown(
        f"<div class='kpi-card'><div class='kpi-label'>Total Sets</div>"
        f"<div class='kpi-value'>{summary['total_sets']}</div></div>",
        unsafe_allow_html=True,
    )
    k4.markdown(
        f"<div class='kpi-card'><div class='kpi-label'>Active Time</div>"
        f"<div class='kpi-value'>{_format_duration(summary['total_time'])}</div></div>",
        unsafe_allow_html=True,
    )


def _render_training_studio(user_id):
    today_name = datetime.now().strftime("%A")
    today_plan = next(
        (p for p in WEEKLY_FULL_BODY_PLAN if p["day"] == today_name),
        WEEKLY_FULL_BODY_PLAN[0],
    )
    weekly = get_weekly_exercise_progress(user_id)
    by_day_exercise = weekly["by_day_exercise"]

    left_col, right_col = st.columns([1.45, 1], gap="large")

    with left_col:
        st.markdown("#### Exercises")
        # Render the 5 supported exercises cleanly in a 2-column grid
        for row_start in range(0, len(_EXERCISE_GUIDE), 2):
            row_items = _EXERCISE_GUIDE[row_start : row_start + 2]
            grid_cols = st.columns(2, gap="medium")
            for idx_offset, item in enumerate(row_items):
                idx = row_start + idx_offset
                title, ex_name, default_sets, default_reps, desc = item
                with grid_cols[idx_offset]:
                    with st.container(border=True):
                        st.markdown(
                            f"<div class='exercise-card-title'>{title}</div>"
                            f"<div class='exercise-card-desc'>{desc}</div>",
                            unsafe_allow_html=True,
                        )
                        st.caption(f"Recommended: {default_sets} sets × {default_reps} reps")
                        if st.button(
                            "Start",
                            key=f"studio_ex_start_{idx}",
                            width="stretch",
                        ):
                            _start_workout_session(ex_name, default_sets, default_reps)

    with right_col:
        st.markdown(f"#### Today's Plan — {today_name}")
        with st.container(border=True):
            st.markdown(
                f"<div class='day-card-title'>{today_plan['focus']}</div>"
                f"<div class='day-card-focus'>Intensity: {today_plan['intensity']}</div>",
                unsafe_allow_html=True,
            )
            if not today_plan["exercises"]:
                st.info(
                    "Today is a Rest & Recovery day. Stretch, hydrate, or pick any exercise on the left for a bonus session."
                )
            else:
                for idx, item in enumerate(today_plan["exercises"]):
                    ex_name = item["name"]
                    sets = item["sets"]
                    reps = item["reps"]
                    logged = by_day_exercise.get((today_name, ex_name))
                    status_html = (
                        f"<span class='status-pill status-pill-success'>{logged['reps']} reps</span>"
                        if logged
                        else "<span class='status-pill'>Not started</span>"
                    )
                    c_info, c_btn = st.columns([1.7, 1], vertical_alignment="center")
                    with c_info:
                        st.markdown(
                            f"""
                            <div class="plan-exercise-mini">
                                <div class="plan-exercise-name">{ex_name}</div>
                                <div class="plan-exercise-meta">{sets}×{reps} • {item['target']}</div>
                                <div style="margin-top: 6px;">{status_html}</div>
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )
                    with c_btn:
                        if st.button(
                            "Start ",
                            key=f"today_start_{idx}",
                            width="stretch",
                        ):
                            _start_workout_session(ex_name, sets, reps)

        st.markdown("#### Camera & Form Tips")
        with st.container(border=True):
            st.markdown(
                """
                <ul class="tips-list">
                    <li>Place your camera 5–7 ft away so your full body is visible.</li>
                    <li>Face front for Shoulder Press &amp; Biceps Curls; 45° side angle works best for Squats, Push-ups &amp; Lunges.</li>
                    <li>Allow browser webcam permission when starting a session for live AI voice cues.</li>
                </ul>
                """,
                unsafe_allow_html=True,
            )


def _render_day_card(day_plan, today_name, by_day_exercise):
    day_name = day_plan["day"]
    intensity = day_plan["intensity"]
    badge_cls = (
        "status-pill-error"
        if intensity == "High"
        else ("status-pill-success" if intensity in ("Light", "Rest") else "status-pill-warning")
    )
    today_badge = " <span class='status-pill status-pill-success'>TODAY</span>" if day_name == today_name else ""

    with st.container(border=True):
        st.markdown(
            f"""
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:4px;">
                <div class="day-card-title">{day_name}{today_badge}</div>
                <span class="status-pill {badge_cls}">{intensity}</span>
            </div>
            <div class="day-card-focus">{day_plan['focus']}</div>
            """,
            unsafe_allow_html=True,
        )

        exercises = day_plan["exercises"]
        if not exercises:
            st.caption("Rest, hydration, and light mobility stretching.")
            return

        for idx, item in enumerate(exercises):
            ex_name = item["name"]
            sets = item["sets"]
            reps = item["reps"]
            logged = by_day_exercise.get((day_name, ex_name))
            status_text = f"{logged['reps']} reps" if logged else "Scheduled"
            c_left, c_right = st.columns([1.8, 1], vertical_alignment="center")
            with c_left:
                st.markdown(
                    f"""
                    <div class="plan-exercise-mini">
                        <div class="plan-exercise-name">{ex_name}</div>
                        <div class="plan-exercise-meta">{sets}×{reps} • {status_text}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            with c_right:
                if st.button(
                    "Start ",
                    key=f"weekly_start_{day_name}_{idx}",
                    width="stretch",
                ):
                    _start_workout_session(ex_name, sets, reps)


def _render_weekly_plan(user_id):
    weekly = get_weekly_exercise_progress(user_id)
    completed_exercises = weekly["completed_exercises"]
    active_days = weekly["active_days"]
    by_day_exercise = weekly["by_day_exercise"]
    by_exercise = weekly["by_exercise"]

    today_name = datetime.now().strftime("%A")
    done_count = sum(1 for ex in EXERCISE_OPTIONS if ex in completed_exercises)
    total_count = len(EXERCISE_OPTIONS)
    pct = int((done_count / total_count) * 100) if total_count else 0

    day_chips_html = []
    for day_plan in WEEKLY_FULL_BODY_PLAN:
        day_name = day_plan["day"]
        short = day_name[:3]
        classes = ["day-chip"]
        prefix = ""
        if day_name in active_days:
            classes.append("day-chip-done")
            prefix = ""
        if day_name == today_name:
            classes.append("day-chip-today")
            short = f"{short} (Today)"
        day_chips_html.append(f"<span class='{' '.join(classes)}'>{prefix}{short}</span>")

    ex_chips_html = []
    for ex_name in EXERCISE_OPTIONS:
        stats = by_exercise.get(ex_name)
        if stats:
            ex_chips_html.append(
                f"<span class='day-chip day-chip-done'>{ex_name} ({stats['reps']} reps)</span>"
            )
        else:
            ex_chips_html.append(f"<span class='day-chip'>{ex_name}</span>")

    st.markdown(
        f"""
        <div class="weekly-summary-card">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <div>
                    <strong style="color: var(--primary-cyan); font-size: 0.94rem;">Full-Body Weekly Split (Week of {weekly['week_start']})</strong>
                    <div style="font-size: 0.82rem; color: var(--text-secondary);">All 5 exercises distributed Monday–Saturday + Sunday recovery</div>
                </div>
                <span class="status-pill status-pill-success">{done_count} / {total_count} Exercises Done</span>
            </div>
            <div class="progress-bar-container">
                <div class="progress-bar-fill" style="width: {pct}%;"></div>
            </div>
            <div class="weekly-day-strip">{''.join(day_chips_html)}</div>
            <div class="weekly-day-strip">{''.join(ex_chips_html)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Render Monday–Saturday in clean 3-column rows, then Sunday recovery card
    row1_cols = st.columns(3, gap="medium")
    for col, day_plan in zip(row1_cols, WEEKLY_FULL_BODY_PLAN[:3]):
        with col:
            _render_day_card(day_plan, today_name, by_day_exercise)

    st.markdown("<div style='height: 0.5rem;'></div>", unsafe_allow_html=True)
    row2_cols = st.columns(3, gap="medium")
    for col, day_plan in zip(row2_cols, WEEKLY_FULL_BODY_PLAN[3:6]):
        with col:
            _render_day_card(day_plan, today_name, by_day_exercise)

    st.markdown("<div style='height: 0.5rem;'></div>", unsafe_allow_html=True)
    _render_day_card(WEEKLY_FULL_BODY_PLAN[6], today_name, by_day_exercise)


def _render_analytics(user_id, username):
    history_rows = get_users_exercises(user_id, username)

    if not history_rows:
        st.info("No workout history found yet. Complete a workout to see your charts and daily logs here!")
        return

    df = pd.DataFrame(
        [
            {
                "Exercise": row["exercise_name"],
                "Reps": row["reps"],
                "Sets": row["sets"],
                "Time (sec)": row["time"],
                "Date": row["created_at"],
            }
            for row in history_rows
        ]
    )
    df["Date"] = pd.to_datetime(df["Date"]).dt.date

    exercises_present = ["All Exercises"] + sorted(df["Exercise"].unique().tolist())
    selected_filter = st.selectbox("Filter by Exercise", exercises_present, key="history_filter")
    filtered_df = df if selected_filter == "All Exercises" else df[df["Exercise"] == selected_filter]

    chart_col, table_col = st.columns([1, 1.35], gap="large")
    with chart_col:
        with st.container(border=True):
            st.markdown("##### Reps by Exercise")
            by_exercise = filtered_df.groupby("Exercise")["Reps"].sum().sort_values(ascending=False)
            st.bar_chart(by_exercise)

    with table_col:
        with st.container(border=True):
            st.markdown("##### Daily Breakdown")
            agg_df = (
                filtered_df.groupby(["Date", "Exercise"], as_index=False)
                .agg({"Reps": "sum", "Sets": "sum", "Time (sec)": "sum"})
                .sort_values(by="Date", ascending=False)
            )
            st.dataframe(agg_df, width="stretch", hide_index=True)


def main():
    st.set_page_config(
        page_icon=":material/fitness_center:",
        page_title="AI Real-time GYM Coach",
        initial_sidebar_state="expanded",
        layout="wide",
    )

    load_css(os.path.join(os.getcwd(), "static", "style.css"))
    inject_local_font(os.path.join(os.getcwd(), "static", "AdobeClean.otf"), "AdobeClean")

    init_db()
    initial_session_defaults()

    if not render_login_wall():
        return

    if "voice_pipeline" not in st.session_state:
        try:
            api_key = os.environ.get("GROQ_API_KEY", "")
            if not api_key and hasattr(st, "secrets") and "GROQ_API_KEY" in st.secrets:
                api_key = st.secrets["GROQ_API_KEY"]

            groq_client = Groq(api_key=api_key)
            llm_coach = LLMCoach(groq_client)
            tts = TextToSpeech()
            st.session_state.voice_pipeline = VoicePipeline(llm_coach, tts)
        except Exception:
            st.session_state.voice_pipeline = None

    _render_sidebar()

    workout_started = st.session_state.get("workout_started", False)
    pill_class = "status-pill-success" if workout_started else "status-pill-warning"
    pill_text = "Workout in progress" if workout_started else "Ready to train"
    today_name = datetime.now().strftime("%A")

    head_left, head_right = st.columns([2.3, 1], vertical_alignment="center")
    with head_left:
        st.markdown(
            """
            <h1 class="hero-title">Apna AI Coach</h1>
            <p class="hero-subtitle">Your camera counts the reps. Your coach calls out your form.</p>
            """,
            unsafe_allow_html=True,
        )
    with head_right:
        st.markdown(
            f"""
            <div style="display:flex; justify-content:flex-end; gap:8px; flex-wrap:wrap;">
                <span class="status-pill">{today_name}</span>
                <span class="status-pill {pill_class}"><span class="pulse-dot"></span> {pill_text}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if not workout_started:
        _coach_panel()

    user_id = st.session_state.get("user_id")
    username = st.session_state.get("username")

    if workout_started:
        cam_col, hud_col = st.columns([1.45, 1], gap="large")
        with cam_col:
            with st.container(border=True):
                st.markdown(f"#### Live AI Camera — {st.session_state.get('exercise_type')}")
                context = webrtc_streamer(
                    key="exercise-analysis",
                    mode=WebRtcMode.SENDRECV,
                    video_processor_factory=VideoProcessorClass,
                    rtc_configuration=RTC_CONFIGURATION,
                    media_stream_constraints={"video": True, "audio": False},
                    async_processing=True,
                )
                inject_webrtc_styles()
        with hud_col:
            live_metrics_hud(context)
    else:
        _render_kpi_strip(user_id)
        st.markdown("<div style='height: 0.75rem;'></div>", unsafe_allow_html=True)

        tab_studio, tab_weekly, tab_analytics = st.tabs(
            ["Today", "This week", "History"]
        )
        with tab_studio:
            _render_training_studio(user_id)
        with tab_weekly:
            _render_weekly_plan(user_id)
        with tab_analytics:
            _render_analytics(user_id, username)


if __name__ == "__main__":
    main()
