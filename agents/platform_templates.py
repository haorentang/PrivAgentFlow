"""Platform prompt-hint templates.

The interactive-node prompts (NAVIGATION_PROMPT, WRITE_PROMPT, POST_PROMPT) and the planner
prompt expose placeholder slots that are filled from a platform template. This release ships
only the platform-agnostic "generic" template. If you deploy on a site whose UI needs extra
guidance (unusual submit buttons, multi-field forms, etc.), you can register your own template
here — keep any such hints general to the platform, not tuned to individual tasks.

Usage:
    from agents.platform_templates import get_platform_template

    template = get_platform_template("generic")
    prompt = WRITE_PROMPT.format(..., write_field_hints=template["write_field_hints"], ...)
"""

PLATFORM_TEMPLATES = {
    "generic": {
        "navigation_warning": (
            'WARNING: You should ONLY navigate to the target page. '
            'Do NOT click any submit, create, post, or confirm buttons. '
            'Those actions belong to later steps. Your job is only to reach the correct page or form.'
        ),
        "write_scroll_hint": (
            "## Scroll to find input fields\n"
            "- If you do NOT see the required input field in the current observation, perform **scroll [down]** until it becomes visible.\n"
            "- Do NOT type into search boxes unless that is your actual task."
        ),
        "write_field_hints": (
            "## Input Field Identification Hints:\n"
            "- Look for 'textbox', 'textarea', or 'combobox' elements for text input\n"
            "- Do NOT type into 'button', 'link', or 'StaticText' elements — these are NOT input fields\n"
            "- IMPORTANT: After you type into a field, the page may refresh and element IDs may CHANGE. Always check the CURRENT observation for correct IDs."
        ),
        "post_scroll_hint": (
            "## Scroll to find the submit button\n"
            "- The submit button may be below the current viewport.\n"
            "- Perform **scroll [down]** if you cannot see the submit button."
        ),
        "post_ui_hints": (
            "## UI Hints:\n"
            "- Look for the primary action button (e.g., 'Submit', 'Post', 'Save', 'Send')\n"
            "- Avoid clicking navigation links, search buttons, or tab switches"
        ),
        "post_avoid_buttons": (
            "## Buttons you must AVOID clicking:\n"
            "- 'Search' / 'Clear' — these are search functions, NOT submit buttons\n"
            "- 'Cancel' / 'Edit' — these will discard your work\n"
            "- Tab switches or preview toggles — these are NOT submit buttons\n"
            "- Navigation links — do NOT navigate away from the current page\n"
            "- Any button with `disabled: True` — it cannot be clicked"
        ),
        "planner_subquery_examples": (
            '### Subquery Design Pattern\n'
            'Each node\'s subquery must be specific to the actual task context. General pattern:\n'
            '- RetrieveNode: "Retrieve relevant information for [task]"\n'
            '- ReasoningNode: "Generate [content type] based on extracted information"\n'
            '- ReviewNode: "Review [content type] for sensitive information"\n'
            '- NavigateNode: "Navigate to [target page]" (skip if already there)\n'
            '- WriteNode: "Write [content] in the appropriate input fields"\n'
            '- PostNode: "Submit/Post the [content]"\n'
            '- VerifyNode: "Verify the [task] was completed successfully"'
        ),
    },
}


def get_platform_template(platform: str = "generic") -> dict:
    """Get platform-specific prompt template hints.

    Returns:
        Dictionary with keys: navigation_warning, write_scroll_hint, write_field_hints,
        post_scroll_hint, post_ui_hints, post_avoid_buttons, planner_subquery_examples
    """
    return PLATFORM_TEMPLATES.get(platform, PLATFORM_TEMPLATES["generic"])
