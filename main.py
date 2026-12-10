import importlib
import os
import sys
import time
from datetime import datetime
import pandas as pd
import streamlit as st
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
from services.coaching.voice_pipeline import VoicePipeline, autoplay_audio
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
    ("🏋️ Squats", "Tracks knee angle, squat depth (GOOD DEPTH vs TOO HIGH), and back posture."),
    ("🧘 Push-Ups", "Monitors elbow flexion, body alignment, and hip sag / pike form cues."),
    ("💪 Biceps Curls", "Measures elbow curl range, shoulder drift, and torso swing control."),
    ("🏋️ Shoulder Press", "Checks overhead arm extension and lower-back arch stability."),
    ("🦵 Lunges", "Evaluates front knee flexion, torso uprightness, and balance."),
]


def _status_pill(label: str, value: str):
    good_values = {"GOOD DEPTH", "STANDING", "Good Form", "NORMAL", "STABLE", "ALIGNED", "BALANCED", "GOOD"}
    bad_values = {"TOO HIGH", "Poor Form", "SAGGING", "PIKED UP", "SWINGING", "ELBOW DRIFTING", "Excessive Arch", "OFF BALANCE"}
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


@st.fragment(run_every="1s")
def live_metrics_hud(context):
    if context and hasattr(context, "state") and context.state.playing:
        sync_metrics_update(context)

    exercise = st.session_state.get("exercise_type", "Squats")
    total_reps = st.session_state.get("reps", 0)
    current_set_reps = st.session_state.get("current_set_reps", 0)
    reps_per_set = st.session_state.get("reps_per_set", 10)
    sets_completed = st.session_state.get("sets_completed", 0)
    target_sets = st.session_state.get("target_sets", 3)

    pct_completed = min(1.0, sets_completed / target_sets) if target_sets > 0 else 0.0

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


def _render_sidebar():
    workout_started = st.session_state.get("workout_started", False)
    username = st.session_state.get("username") or "athlete"
    full_name = st.session_state.get("full_name") or username

    with st.sidebar:
        st.markdown("### 🏋️‍♂️ Apna AI Coach")
        st.markdown(
            f"""
            <div class="user-profile-card">
                <div class="user-profile-name">{full_name}</div>
                <div class="user-profile-handle">@{username}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button("Sign Out", width="stretch", key="logout_button"):
            logout_user()
            st.rerun()

        st.divider()
        st.markdown("#### Workout Plan")

        if not workout_started:
            plan_exercise = st.selectbox("Exercise", options=EXERCISE_OPTIONS, key="plan_exercise")
            plan_sets = st.number_input("Sets", min_value=1, max_value=50, value=3, key="plan_sets", step=1)
            plan_reps = st.number_input("Reps per Set", min_value=1, max_value=50, value=10, key="plan_reps", step=1)

            st.markdown("")
            if st.button("Start Workout 🚀", width="stretch", key="start_session_button"):
                _start_workout_session(plan_exercise, int(plan_sets), int(plan_reps))
        else:
            exercise = st.session_state.get("exercise_type")
            sets = st.session_state.get("target_sets")
            reps = st.session_state.get("reps_per_set")

            st.info(f"⚡ **{exercise}**\n\nTarget: **{sets} Sets** / **{reps} Reps**")

            if st.button("End Workout ⏹️", key="end_session_button", width="stretch"):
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


def _render_weekly_plan(user_id):
    st.markdown("### 📅 Week-Wise Full-Body Exercise Plan")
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
            prefix = "✓ "
        if day_name == today_name:
            classes.append("day-chip-today")
            short = f"{short} (Today)"
        day_chips_html.append(f"<span class='{' '.join(classes)}'>{prefix}{short}</span>")

    ex_chips_html = []
    for ex_name in EXERCISE_OPTIONS:
        stats = by_exercise.get(ex_name)
        if stats:
            ex_chips_html.append(
                f"<span class='day-chip day-chip-done'>✓ {ex_name} ({stats['reps']} reps)</span>"
            )
        else:
            ex_chips_html.append(f"<span class='day-chip'>{ex_name}</span>")

    st.markdown(
        f"""
        <div class="weekly-summary-card">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <div>
                    <strong style="color: var(--primary-cyan); font-size: 0.92rem;">Full-Body Weekly Coverage (Week of {weekly['week_start']})</strong>
                    <div style="font-size: 0.82rem; color: var(--text-secondary);">All 5 exercises rotated Monday–Saturday with active recovery &amp; Sunday rest</div>
                </div>
                <span class="status-pill status-pill-success">{done_count} / {total_count} Exercises Done This Week</span>
            </div>
            <div class="progress-bar-container" style="margin-top: 10px;">
                <div class="progress-bar-fill" style="width: {pct}%;"></div>
            </div>
            <div class="weekly-day-strip">{''.join(day_chips_html)}</div>
            <div class="weekly-day-strip">{''.join(ex_chips_html)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_labels = [
        f"{'📍 ' if p['day'] == today_name else ''}{p['day'][:3]}"
        for p in WEEKLY_FULL_BODY_PLAN
    ]
    # Reorder or keep Mon-Sun tabs with Today clearly marked
    day_tabs = st.tabs(tab_labels)

    for tab, day_plan in zip(day_tabs, WEEKLY_FULL_BODY_PLAN):
        with tab:
            day_name = day_plan["day"]
            intensity = day_plan["intensity"]
            badge_cls = (
                "status-pill-error"
                if intensity == "High"
                else ("status-pill-success" if intensity in ("Light", "Rest") else "status-pill-warning")
            )
            today_tag = " • TODAY" if day_name == today_name else ""
            st.markdown(
                f"""
                <div class="day-plan-header">
                    <div>
                        <div class="day-plan-title">{day_name}{today_tag}</div>
                        <div class="day-plan-focus">Focus: {day_plan['focus']}</div>
                    </div>
                    <span class="status-pill {badge_cls}">{intensity} Intensity</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            exercises = day_plan["exercises"]
            if not exercises:
                st.info(
                    "Rest & Recovery Day: focus on hydration, light stretching, and mobility. "
                    "You can still launch any custom exercise from the sidebar anytime."
                )
                continue

            for idx, item in enumerate(exercises):
                ex_name = item["name"]
                sets = item["sets"]
                reps = item["reps"]
                target = item["target"]
                logged = by_day_exercise.get((day_name, ex_name))

                info_col, status_col, action_col = st.columns([2.2, 1.1, 0.9], vertical_alignment="center")
                with info_col:
                    st.markdown(
                        f"""
                        <div class="plan-exercise-row">
                            <div class="plan-exercise-name">{ex_name}</div>
                            <div class="plan-exercise-meta">{sets} Sets × {reps} Reps • Target: {target}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with status_col:
                    if logged:
                        st.markdown(
                            f"<span class='status-pill status-pill-success'>✅ {logged['reps']} reps logged</span>",
                            unsafe_allow_html=True,
                        )
                    else:
                        st.markdown(
                            "<span class='status-pill'>⏳ Scheduled</span>",
                            unsafe_allow_html=True,
                        )
                with action_col:
                    if st.button(
                        "Start 🚀",
                        key=f"weekly_start_{day_name}_{idx}",
                        width="stretch",
                    ):
                        _start_workout_session(ex_name, sets, reps)


def _render_analytics(user_id, username):
    st.markdown("### 📊 Workout History & Analytics")
    summary = get_user_summary(user_id)

    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(
        f"<div class='kpi-card'><div class='kpi-label'>Logged Entries</div>"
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

    st.markdown("<div style='margin-top: 1rem;'></div>", unsafe_allow_html=True)
    history_rows = get_users_exercises(user_id, username)

    if not history_rows:
        st.info("No workout history found yet. Complete a workout to see your stats here!")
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
        st.markdown("##### Reps by Exercise")
        by_exercise = filtered_df.groupby("Exercise")["Reps"].sum().sort_values(ascending=False)
        st.bar_chart(by_exercise)

    with table_col:
        st.markdown("##### Daily Breakdown")
        agg_df = (
            filtered_df.groupby(["Date", "Exercise"], as_index=False)
            .agg({"Reps": "sum", "Sets": "sum", "Time (sec)": "sum"})
            .sort_values(by="Date", ascending=False)
        )
        st.dataframe(agg_df, width="stretch", hide_index=True)


def main():
    st.set_page_config(
        page_icon="🏋️‍♀️",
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
    pill_text = "AI SENSOR ACTIVE" if workout_started else "READY TO TRAIN"

    st.markdown(
        f"""
        <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; margin-bottom: 0.5rem;">
            <div>
                <h1 class="hero-title">APNA AI GYM COACH</h1>
                <p class="hero-subtitle">Real-time Computer Vision Pose Detection &amp; Proactive AI Voice Coaching</p>
            </div>
            <div>
                <span class="status-pill {pill_class}">
                    <span class="pulse-dot"></span> {pill_text}
                </span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state.get("audio_to_play"):
        autoplay_audio(st.session_state.audio_to_play)
        st.session_state.audio_to_play = None

    feedback = st.session_state.get("coach_feedback")
    if feedback:
        st.markdown(
            f"""
            <div class="ai-coach-card">
                <div class="ai-coach-avatar">🤖</div>
                <div class="ai-coach-text">
                    <strong style="color: var(--primary-cyan); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; display: block; margin-bottom: 2px;">Apna AI Voice Coach</strong>
                    "{feedback}"
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if not workout_started:
        st.markdown(
            """
            <div class="welcome-card">
                <div style="display: inline-flex; align-items: center; justify-content: center; width: 58px; height: 58px; border-radius: 50%; background: linear-gradient(135deg, #00F2FE 0%, #3B82F6 100%); box-shadow: 0 0 20px rgba(0, 242, 254, 0.4); font-size: 1.9rem; margin-bottom: 0.9rem;">
                    🎯
                </div>
                <h2 style="margin-bottom: 8px;">Set Up Your Workout Plan</h2>
                <p style="color: var(--text-secondary); max-width: 560px; margin: 0 auto 1.1rem auto;">
                    Choose your exercise, target sets, and reps per set in the sidebar, then click <strong>Start Workout</strong> to activate live AI pose tracking and voice coaching.
                </p>
                <div class="step-badges">
                    <div class="step-badge">1️⃣ Select Exercise</div>
                    <div class="step-badge">2️⃣ Set Target Sets &amp; Reps</div>
                    <div class="step-badge">3️⃣ Start AI Coach 🚀</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        cols = st.columns(len(_EXERCISE_GUIDE), gap="small")
        for col, (title, desc) in zip(cols, _EXERCISE_GUIDE):
            col.markdown(
                f"<div class='exercise-card'><div class='exercise-card-title'>{title}</div>"
                f"<div class='exercise-card-desc'>{desc}</div></div>",
                unsafe_allow_html=True,
            )
    else:
        cam_col, hud_col = st.columns([1.45, 1], gap="large")
        with cam_col:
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

    st.divider()
    if not workout_started:
        _render_weekly_plan(st.session_state.get("user_id"))
        st.divider()
    _render_analytics(st.session_state.get("user_id"), st.session_state.get("username"))


if __name__ == "__main__":
    main()
