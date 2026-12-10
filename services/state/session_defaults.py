import streamlit as st

_WORKOUT_RESET_DEFAULTS = {
    "reps": 0,
    "sets_completed": 0,
    "current_set_reps": 0,
    "current_sets_reps": 0,
    "workout_complete": False,
    "workout_completed": False,
    "last_notified_sets_completed": 0,
    "last_notified_workout_complete": False,
    "last_notified_workout_completed": False,
    "last_saved_sets_completed": 0,
    "last_saved_reps": 0,
    "set_cycle_started_at": 0.0,
    "audio_to_play": None,
    "coach_feedback": None,
    "knee_angle": 0,
    "back_angle": 0,
    "elbow_angle": 0,
    "front_knee_angle": 0,
    "torso_angle": 0,
    "depth_status": "N/A",
    "body_alignment": "N/A",
    "body_alingment": "N/A",
    "hip_position": "N/A",
    "hip_status": "N/A",
    "shoulder_status": "N/A",
    "swing_status": "N/A",
    "extension_status": "N/A",
    "back_arch_status": "N/A",
    "balance_status": "N/A",
}


def initial_session_defaults():
    defaults = {
        "target_sets": 3,
        "reps_per_set": 10,
        "exercise_type": "Squats",
        "last_exercise_type": "Squats",
        "username": None,
        "full_name": None,
        "user_id": None,
        "workout_started": False,
        "plan_exercise": "Squats",
        "plan_sets": 3,
        "plan_reps": 10,
        **_WORKOUT_RESET_DEFAULTS,
    }

    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def reset_workout_session():
    for key, value in _WORKOUT_RESET_DEFAULTS.items():
        st.session_state[key] = value


initial_session_default = initial_session_defaults
