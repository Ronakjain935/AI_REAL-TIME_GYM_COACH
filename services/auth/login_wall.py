import streamlit as st
from services.persistence.exercise_repository import (
    authenticate_user,
    register_user,
    set_user_password,
)
from services.state.session_defaults import reset_workout_session


def _complete_login(user):
    st.session_state["user_id"] = user["id"]
    st.session_state["username"] = user["username"]
    st.session_state["full_name"] = user["full_name"] or user["username"]
    st.session_state["workout_started"] = False
    st.session_state.pop("pending_legacy_user", None)
    reset_workout_session()
    st.rerun()


def logout_user():
    st.session_state["user_id"] = None
    st.session_state["username"] = None
    st.session_state["full_name"] = None
    st.session_state["workout_started"] = False
    st.session_state.pop("pending_legacy_user", None)
    reset_workout_session()


def render_login_wall():
    if st.session_state.get("user_id") is not None:
        return True

    st.markdown(
        """
        <div class="auth-hero">
            <div class="auth-logo-badge">🏋️‍♂️</div>
            <h1 class="hero-title">APNA AI GYM COACH</h1>
            <p class="hero-subtitle">Real-time Computer Vision Pose Analysis &amp; Proactive Voice Coaching</p>
            <div class="auth-feature-row">
                <span class="auth-feature-pill">🎥 Live WebRTC Tracking</span>
                <span class="auth-feature-pill">📐 Form &amp; Depth Cues</span>
                <span class="auth-feature-pill">🗣️ AI Voice Feedback</span>
                <span class="auth-feature-pill">📊 Progress Analytics</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, center_col, _ = st.columns([1, 1.5, 1])
    with center_col:
        pending_legacy = st.session_state.get("pending_legacy_user")

        if pending_legacy:
            st.markdown(
                f"""
                <div class="auth-card-header">
                    <h3>Secure Legacy Account</h3>
                    <p>Set a password for <strong>@{pending_legacy['username']}</strong> to keep your existing workout history protected.</p>
                </div>
                """,
                unsafe_allow_html=True,
            )
            with st.form("legacy_password_form", clear_on_submit=False):
                new_pw = st.text_input(
                    "New Password",
                    type="password",
                    placeholder="At least 6 characters",
                )
                confirm_pw = st.text_input(
                    "Confirm Password",
                    type="password",
                    placeholder="Re-enter password",
                )
                c1, c2 = st.columns(2)
                save_btn = c1.form_submit_button("Save & Sign In 🔐", width="stretch")
                cancel_btn = c2.form_submit_button("Back", width="stretch")

                if cancel_btn:
                    st.session_state.pop("pending_legacy_user", None)
                    st.rerun()

                if save_btn:
                    if new_pw != confirm_pw:
                        st.error("Passwords do not match.")
                    else:
                        updated_user, err = set_user_password(pending_legacy["id"], new_pw)
                        if err:
                            st.error(err)
                        elif updated_user:
                            _complete_login(updated_user)
            return False

        signin_tab, signup_tab = st.tabs(["Sign In", "Create Account"])

        with signin_tab:
            with st.form("signin_form", clear_on_submit=False):
                st.markdown(
                    """
                    <div class="auth-card-header">
                        <h3>Welcome Back, Athlete</h3>
                        <p>Sign in with your username and password to resume training.</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                username = st.text_input("Username", placeholder="e.g. ronakjain", key="signin_username")
                password = st.text_input("Password", type="password", placeholder="Enter your password", key="signin_password")
                submit_signin = st.form_submit_button("Sign In & Train ⚡", width="stretch")

                if submit_signin:
                    status, user, msg = authenticate_user(username, password)
                    if status == "ok" and user is not None:
                        _complete_login(user)
                    elif status == "needs_password_setup" and user is not None:
                        st.session_state["pending_legacy_user"] = {
                            "id": user["id"],
                            "username": user["username"],
                        }
                        st.info(msg)
                        st.rerun()
                    else:
                        st.error(msg or "Sign in failed.")

        with signup_tab:
            with st.form("signup_form", clear_on_submit=False):
                st.markdown(
                    """
                    <div class="auth-card-header">
                        <h3>Create Athlete Profile</h3>
                        <p>Track your reps, sets, form metrics, and workout streaks in SQLite.</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                full_name = st.text_input("Full Name (optional)", placeholder="e.g. Ronak Jain", key="signup_fullname")
                new_username = st.text_input("Username", placeholder="e.g. ronak_fit (min 3 chars, no spaces)", key="signup_username")
                new_password = st.text_input("Password", type="password", placeholder="At least 6 characters", key="signup_password")
                confirm_password = st.text_input("Confirm Password", type="password", placeholder="Re-enter password", key="signup_confirm")
                submit_signup = st.form_submit_button("Create Account 🚀", width="stretch")

                if submit_signup:
                    if new_password != confirm_password:
                        st.error("Passwords do not match.")
                    else:
                        user, err = register_user(new_username, new_password, full_name=full_name)
                        if err:
                            st.error(err)
                        elif user is not None:
                            _complete_login(user)

    return False
