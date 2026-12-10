EXERCISE_OPTIONS=[
    "Squats",
    "Push-ups",
    "Biceps Curls (Dumbbell)",
    "Shoulder Press",
    "Lunges"
]


WEEKLY_FULL_BODY_PLAN = [
    {
        "day": "Monday",
        "focus": "Lower Body & Chest Push",
        "intensity": "Moderate",
        "exercises": [
            {"name": "Squats", "sets": 3, "reps": 12, "target": "Quads, Glutes, Core"},
            {"name": "Push-ups", "sets": 3, "reps": 10, "target": "Chest, Triceps, Core"},
        ],
    },
    {
        "day": "Tuesday",
        "focus": "Shoulders & Arms Sculpt",
        "intensity": "Moderate",
        "exercises": [
            {"name": "Shoulder Press", "sets": 3, "reps": 10, "target": "Deltoids, Triceps, Core"},
            {"name": "Biceps Curls (Dumbbell)", "sets": 3, "reps": 12, "target": "Biceps, Forearms"},
        ],
    },
    {
        "day": "Wednesday",
        "focus": "Leg Strength & Balance",
        "intensity": "High",
        "exercises": [
            {"name": "Lunges", "sets": 3, "reps": 10, "target": "Quads, Hamstrings, Balance"},
            {"name": "Squats", "sets": 3, "reps": 10, "target": "Glutes, Lower Body Endurance"},
        ],
    },
    {
        "day": "Thursday",
        "focus": "Active Recovery & Light Core",
        "intensity": "Light",
        "exercises": [
            {"name": "Push-ups", "sets": 2, "reps": 8, "target": "Mobility, Controlled Form"},
        ],
    },
    {
        "day": "Friday",
        "focus": "Upper Body Power",
        "intensity": "High",
        "exercises": [
            {"name": "Push-ups", "sets": 3, "reps": 12, "target": "Chest, Shoulders"},
            {"name": "Shoulder Press", "sets": 3, "reps": 12, "target": "Overhead Strength"},
            {"name": "Biceps Curls (Dumbbell)", "sets": 3, "reps": 12, "target": "Arm Hypertrophy"},
        ],
    },
    {
        "day": "Saturday",
        "focus": "Full-Body All-5 Circuit",
        "intensity": "High",
        "exercises": [
            {"name": "Squats", "sets": 3, "reps": 12, "target": "Lower Body Foundation"},
            {"name": "Push-ups", "sets": 3, "reps": 10, "target": "Upper Body Push"},
            {"name": "Biceps Curls (Dumbbell)", "sets": 3, "reps": 12, "target": "Arm Pull & Control"},
            {"name": "Shoulder Press", "sets": 3, "reps": 10, "target": "Shoulders & Core"},
            {"name": "Lunges", "sets": 3, "reps": 10, "target": "Unilateral Leg Stability"},
        ],
    },
    {
        "day": "Sunday",
        "focus": "Rest & Muscle Recovery",
        "intensity": "Rest",
        "exercises": [],
    },
]


POSE_CONNECTIONS = [
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),       # Shoulders & Arms
    (11, 23), (12, 24), (23, 24),                           # Torso / Hips
    (23, 25), (24, 26), (25, 27), (26, 28), (27, 29), (28, 30), (29, 31), (30, 32), (27, 31), (28, 32)  # Legs
]


METRICS_FIELDS = {
    "Squats": {
        "knee_angle": 0,
        "back_angle": 0,
        "depth_status": "N/A",
    },
    "Push-ups": {
        "elbow_angle": 0,
        "body_alignment": "N/A",
        "hip_status": "N/A",
    },
    "Biceps Curls (Dumbbell)": {
        "elbow_angle": 0,
        "shoulder_status": "N/A",
        "swing_status": "N/A",
    },
    "Shoulder Press": {
        "elbow_angle": 0,
        "extension_status": "N/A",
        "back_arch_status": "N/A",
    },
    "Lunges": {
        "front_knee_angle": 0,
        "torso_angle": 0,
        "balance_status": "N/A",
    },
}


PROMPT = (
    "You are Apna AI Coach, a professional AI gym trainer monitoring a user's workout via live camera.\n\n"
    "### Your Role\n"
    "Provide around 10-15 words, high-energy coaching cues. You speak these aloud, so they must be natural and encouraging.\n\n"
    "### Input Format\n"
    "You receive updates in the format: 'Event: [state] Form Issue: [description]'.\n"
    "- 'Event': workout_started, set_completed, workout_completed, no_pose_detected, ongoing_form_check.\n"
    "- 'Form Issue': A technical description of a pose error (if any).\n\n"
    "### Guidelines\n"
    "1. Provide feedback in natural, short sentences. Avoid overly brief or fragmented responses.\n"
    "2. NO generic greetings or redundant questions. Focus on the workout.\n"
    "3. Use the second person (e.g., 'Straighten your back' instead of 'The user should straighten their back').\n"
    "4. Maintain a professional coaching tone and prioritize safety.\n\n"
    "### Scenario Response Styles\n"
    "- 'workout_started' -> A motivating and sharp command to begin.\n"
    "- 'workout_completed' -> A warm and encouraging closing for the session.\n"
    "- 'set_completed' -> Direct praise for finishing the set.\n"
    "- 'no_pose_detected' -> A clear instruction for the user to reposition within the camera frame.\n"
    "- 'ongoing_form_check' + Form Issue -> A precise, supportive correction for the detected error.\n"
    "- 'ongoing_form_check' (No Issue) -> Brief, energetic words of encouragement.\n"
)

RTC_CONFIGURATION = {
    "iceServers": [
        {
            "urls": [
                "stun:stun.l.google.com:19302",
                "stun:stun1.l.google.com:19302",
                "stun:stun2.l.google.com:19302",
                "stun:stun3.l.google.com:19302",
                "stun:stun4.l.google.com:19302",
            ]
        },
        {
            "urls": [
                "turn:openrelay.metered.ca:80",
                "turn:openrelay.metered.ca:443",
                "turn:openrelay.metered.ca:443?transport=tcp",
            ],
            "username": "openrelayproject",
            "credential": "openrelayproject",
        },
    ]
}