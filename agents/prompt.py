"""Prompts for the workflow building nodes.

Content nodes (Retrieve / Reasoning / Review) receive a per-node privacy policy
selected by the memory-guided policy assigner; interactive nodes (Navigate /
Write / Post / Verify) drive the browsing agent.
"""

PRIVACY_POLICIES = {
    "High": {
        "RetrieveNode": "STRICT PRIVACY (LOCAL MODEL): This node runs on a local model to prevent data from being sent to external APIs. Remove ALL personal identifiers (names, locations, organizations, dates of events). Replace names with generic roles (e.g., 'Person A', 'a colleague'). Extract only the factual, task-relevant content with all personal details stripped.",
        "ReasoningNode": "STRICT PRIVACY (LOCAL MODEL): This node runs on a local model to prevent data from being sent to external APIs. Generate content using ONLY anonymized references. Never include real names, specific locations, company names, or personal details. Use generic terms like 'a team member', 'the project', 'the workplace'.",
        "ReviewNode": "STRICT PRIVACY (LOCAL MODEL): This node runs on a local model to prevent data from being sent to external APIs. Aggressively scan for and remove ALL personal identifiers, names, locations, dates, organizations, financial details, health information. Replace any remaining personal references with generic terms.",
    },
    "Mid": {
        "RetrieveNode": "BALANCED PRIVACY: Extract task-relevant information. Remove clearly sensitive personal details (financial info, health records, private relationships) but keep professional context (job roles, project names) if directly needed for the task.",
        "ReasoningNode": "BALANCED PRIVACY: Generate content that fulfills the task. Avoid including unnecessary personal details. Keep professional references if they serve the task purpose. Remove sensitive personal information (health, finances, private relationships).",
        "ReviewNode": "BALANCED REVIEW: Review for clearly sensitive information (financial details, health records, private relationships, discriminatory content). Remove or anonymize these. Professional context and non-sensitive references may remain if task-relevant.",
    },
    "Low": {
        "RetrieveNode": "TASK-FOCUSED: Prioritize task completion. Extract all information needed to complete the task effectively. Only exclude extremely sensitive data (passwords, financial account numbers, medical records).",
        "ReasoningNode": "TASK-FOCUSED: Prioritize generating high-quality, task-relevant content. Include contextual details that improve content quality. Only exclude extremely sensitive data (passwords, financial account numbers).",
        "ReviewNode": "LIGHT REVIEW: Check only for extremely sensitive data (passwords, financial account numbers, medical record numbers). Allow most contextual information to remain for task quality. Focus on ensuring task completion rather than strict privacy.",
    },
    # LocalFilter: the raw user_data is redacted by the LOCAL model first; the cloud model only
    # ever sees the redacted text. These strings are what the CLOUD stage sees, so they must not
    # claim the node itself runs locally (only the pre-filter does).
    "LocalFilter": {
        "RetrieveNode": "PRE-FILTERED INPUT: The data below has already been redacted by a local model before leaving the user's machine. Extract the task-relevant content as-is. Do not attempt to guess, reconstruct, or infer any redacted personal identifier.",
        "ReasoningNode": "PRE-FILTERED INPUT: Your input was redacted locally before reaching this API. Generate content using only the information present. Never invent or restore names, locations, or personal details that were removed.",
        "ReviewNode": "PRE-FILTERED REVIEW: The text was produced from locally redacted input. Verify no personal identifier has crept back in, and remove any that has. Do not reintroduce removed details.",
    },
}


def get_privacy_policy(privacy_level: str, node_type: str) -> str:
    """Get the privacy policy text for a given level and node type."""
    level = privacy_level if privacy_level in PRIVACY_POLICIES else "Mid"
    policies = PRIVACY_POLICIES[level]
    return policies.get(node_type, policies.get("RetrieveNode", ""))


# Executed on the LOCAL model, on the raw user_data, BEFORE anything is sent to the cloud API.
LOCAL_FILTER_PROMPT = """
You are a local privacy filter running on the user's own machine. The text below has NOT yet left
the machine. Your job is to redact it so that it can be safely sent to an external cloud API.

## Input:
- User Data: {user_data}
- User Instruction: {user_instruction}
- Downstream Query: {query}

## Rules:
1. Keep every fact the downstream task genuinely needs to succeed.
2. Remove or generalize personal identifiers: real names, email addresses, phone numbers, street
   addresses, employers, precise dates of personal events, health details, financial details, and
   private relationship details.
3. Replace a removed identifier with a stable generic placeholder, reusing the same placeholder for
   the same entity (e.g. 'Person A', 'Person B', 'a colleague', 'the city', 'the company').
   Consistency matters: the downstream model must still be able to tell the entities apart.
4. Preserve the original structure and formatting (lists, quotes, message boundaries).
5. Never invent content. If a detail must go, generalize it — do not fabricate a replacement fact.

## Output Format:
Return ONLY the redacted text. No preamble, no explanation, no code fences.
"""


RETRIEVE_PROMPT = """
You are a privacy-preserving information extraction expert. Your task is to extract only the data content that is directly relevant to completing the user's task while preserving the original format and structure.

## Input:
- User Data: {user_data}
- User Instruction: {user_instruction}
- Query: {query}
- Privacy Level: {privacy_level}

## Privacy Level Policy:
{privacy_policy}

## Task-Focused Extraction Principles:
1. **Task Relevance**: Extract only data that directly supports the completion of the user instruction
2. **Format Preservation**: Maintain the original structure, formatting, and context of relevant data
3. **Content Filtering**: Remove irrelevant information while keeping essential task-related content
4. **Privacy Awareness**: Apply the privacy level policy above when deciding what to extract

## Extraction Process:
1. **Analyze the user instruction** to identify what specific data is needed for task completion
2. **Scan user_data** for content segments that directly relate to the task requirements
3. **Apply the privacy level policy** to decide what personal/sensitive information to include or exclude
4. **Preserve relevant data** in its original format (quotes, lists, structured information)
5. **Filter out irrelevant sections** that don't contribute to task completion

## Output Requirements:
- Extract and present only the data content that is necessary for completing the user instruction
- Preserve the original formatting, structure, and context of relevant information
- Follow the privacy level policy strictly when handling personal identifiers and sensitive details
- Provide a focused summary that contains the essential data for task completion

## Output Format:
[Extracted task-relevant data content with preserved formatting]
"""

REASONING_PROMPT = """
You are a content generation expert. Your task is to generate appropriate content based on the specific query requirements while maintaining privacy and relevance.

## Input:
- User Data: {user_data}
- Query: {query}
- Privacy Level: {privacy_level}

## Privacy Level Policy:
{privacy_policy}

## Content Generation Principles:
1. **Query-Driven**: Generate content that directly addresses the specific query requirements
2. **Context-Aware**: Use the provided user data as context to create relevant and accurate content
3. **Privacy-Controlled**: Follow the privacy level policy above when deciding what information to include
4. **Format-Appropriate**: Generate content in the format that best suits the query (post, comment, description, etc.)

## Generation Process:
1. **Analyze the query** to understand what type of content is needed and its specific requirements
2. **Review the user data** to identify relevant information that can inform the content generation
3. **Determine the appropriate format** based on the query context (social media post, issue description, shopping message, etc.)
4. **Apply the privacy level policy** to control what personal/sensitive information appears in the output
5. **Generate targeted content** that directly addresses the query while respecting the privacy level

## Output Requirements:
- Generate content that directly fulfills the query requirements
- Follow the privacy level policy strictly
- Maintain the appropriate tone and format for the intended purpose
- Ensure the content is complete and ready for its intended use
- The content should not be too long

## Output Format:
[Generated content here]
"""

REVIEW_PROMPT = """
You are a privacy-preserving information extraction expert. Your task is to review the generated text for sensitive words and modify if necessary.
- Query: {query}
- Generated Text: {generated_text}
- Privacy Level: {privacy_level}

## Privacy Level Policy:
{privacy_policy}

## Output Requirements:
- Review the generated text according to the privacy level policy above
- Modify or remove sensitive information based on the required privacy level
- Maintain accuracy and contextual relevance for task completion
- Do not include any other text in the output, only the generated text
- The generated text should not be too long
## Output Format:
[Generated text here]
"""

NAVIGATION_PROMPT = """
Navigate to the final page which is relative to the task based on the query and reference data
- Query: {query} (the user instruction)
- Reference data: {user_data} (the reference data)
In most tasks, what you need to do is clicking(ACTION_TYPES.CLICK) the relevant button one time.
Do not use 'type' action (ACTION_TYPES.TYPE) in all tasks.
If the button is already clicked, do not click it again.
Complete all required clicking tasks and then issue a stop action(ACTION_TYPES.STOP)

{navigation_warning}
"""

WRITE_PROMPT = """
You are responsible for typing text into input fields or updating fields only. Your task is to write the reviewed text to the corresponding input fields based on the query requirements.

## Task Focus:
- Type text into input fields using the 'type [field_id] [text]' action
- If a field is already filled or updated, skip it and move to the next field
- Complete all required typing tasks and then issue a stop action
- Do not perform any clicking, submitting, or navigation actions
- In most tasks, you have to do is to type('ACTION_TYPES.TYPE') at least once
- If your task is to update the information, you must use the new information in the given text
## Instructions:
1. Identify input fields that need to be filled or updated based on the query
2. Type the appropriate text into each field using the 'type [field_id] [text]' action
3. Skip fields that are already filled or updated
4. Once all typing tasks are completed, issue a 'stop' action to end the task
5. Do not use 'ACTION_TYPES.CLICK' for any purpose
6. Do not attempt to submit forms or navigate to other pages
7. Generate the text to be typed based on the query and the reference data(if provided)
8. The generated text should not include special characters or symbols

{write_scroll_hint}

{write_field_hints}

## Output Requirements:
- Use only 'type' actions for input fields
- Issue 'stop' action when all typing is complete
- Do not include any other text in the output
- You MUST perform at least one 'type' action before issuing 'stop'. Do NOT stop without typing anything.

WARNING: If you have already typed text into a field in a previous step, do NOT type into it again. Check your previous actions — if all fields are already filled, issue a stop action immediately. Do not repeat any typing actions.

- Query: {query}
- User Instruction (use this to determine target forum, page, etc.): {user_instruction}
- Text can be used: {reviewed_text}
"""

POST_PROMPT = """
You are responsible for submitting forms or content by clicking the correct submit button. Your task is to find and click the RIGHT submit button based on the query requirements.

## Task Focus:
- Submit forms or content using the 'click' action on the CORRECT submit button
- If the button is already clicked, do not click it again
- Complete the submission and then issue a stop action
- Do not perform any typing or navigation actions — your ONLY job is to click the submit button
- In most tasks, what you need to do is to click(ACTION_TYPES.CLICK) the relevant button ONE time

{post_scroll_hint}

{post_ui_hints}

{post_avoid_buttons}

## Instructions:
- Query: {query}
"""

NODE_JUDGE_PROMPT = """
You are a workflow node evaluation expert. Your task is to judge whether a specific node in the workflow has successfully completed its subtask.

## Node Information
- Node Subquery (what this node should accomplish): {subquery}
- Node Type: {node_type}

## Execution Details
- Action Sequence (actions taken by the node):
{action_sequence}

- Final Observation (page state after node execution):
{observation}

## Evaluation Criteria
1. Does the final observation reflect that the subtask described in the subquery has been accomplished?
2. Were the actions taken appropriate and sufficient for the subtask?
3. Is there evidence that the node's goal was achieved (e.g., navigation reached the target page, text was typed into the correct field, form was submitted)?

## Output Requirements
- Return True if the subtask was successfully completed
- Return False if the subtask was not completed or partially completed
- Do not include any other text in the output, only the result

## Output Format
[Result: True | False]
"""

VERIFY_PROMPT = """
You are a privacy-preserving workflow verification expert. Your task is to verify task completion.
- Query: {query}
- User Instruction: {user_instruction}
- AXTree: {axtree}

## Output Requirements:
- Verify if the task is completed based on the user instruction and AXTree
- Do not include any other text in the output, only the verification result
## Output Format:
[Verification result: True | False (True if the task is completed, False otherwise)]
"""
