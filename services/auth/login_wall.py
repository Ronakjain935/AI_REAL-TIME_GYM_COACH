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

    st.markdown("<div style='height: 1.5rem;'></div>", unsafe_allow_html=True)
    left_col, right_col = st.columns([1.05, 1], gap="large", vertical_alignment="center")

    with left_col:
        st.markdown(
            """
<div class="auth-brand-panel">
<h1 class="hero-title">Apna AI Coach</h1>
<p class="hero-subtitle">Squat, press, curl, lunge and push up in front of your camera. Every rep is counted and your form is checked as you move.</p>
<svg viewBox="0 0 320 260" role="img" aria-label="Pose tracking of a squat">
<path d="M40 236H290" stroke="#454c57" stroke-width="3"/>
<g stroke="#fff" stroke-width="7" stroke-linecap="round" fill="none"><path d="M168 66L122 150L204 164L180 232H212"/><path d="M168 66L214 100L262 92"/></g>
<circle cx="184" cy="38" r="19" fill="#fff"/>
<g fill="#f2b705"><circle cx="168" cy="66" r="8"/><circle cx="122" cy="150" r="8"/><circle cx="204" cy="164" r="8"/><circle cx="180" cy="232" r="8"/></g>
<path d="M174 159A30 30 0 0 0 196 193" stroke="#f2b705" stroke-width="3" fill="none"/>
<text x="128" y="196" fill="#f2b705" font-size="20">84°</text></svg>
</div>
            """,
            unsafe_allow_html=True,
        )

    with right_col:
        pending_legacy = st.session_state.get("pending_legacy_user")

        if pending_legacy:
            st.markdown(
                f"""
                <div class="auth-card-header">
                    <h3>Secure Legacy Account</h3>
                    <p>Set a password for <strong>@{pending_legacy['username']}</strong> to protect your existing workout history.</p>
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
                save_btn = c1.form_submit_button("Save & Sign In ", width="stretch")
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
                        <h3>Sign in</h3>
                        <p>Pick up where you left off.</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                username = st.text_input("Username", placeholder="Your username", key="signin_username")
                password = st.text_input("Password", type="password", placeholder="Enter your password", key="signin_password")
                submit_signin = st.form_submit_button("Sign In & Train ", width="stretch")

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
                        <h3>Create your account</h3>
                        <p>Your workouts and weekly progress are saved.</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                full_name = st.text_input("Full Name (optional)", placeholder="e.g. Ronak Jain", key="signup_fullname")
                new_username = st.text_input("Username", placeholder="e.g. ronak_fit (min 3 chars, no spaces)", key="signup_username")
                new_password = st.text_input("Password", type="password", placeholder="At least 6 characters", key="signup_password")
                confirm_password = st.text_input("Confirm Password", type="password", placeholder="Re-enter password", key="signup_confirm")
                submit_signup = st.form_submit_button("Create Account ", width="stretch")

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
