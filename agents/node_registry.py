NODE_REGISTRY = [
    {
        "node_type": "RetrieveNode",
        "function": "Extract information related to the 'User Instruction' from 'User Data' and generate a summary",
        "privacy_level": "High | Medium | Low",
        "node_input": "WorkflowState",
        "node_output": "WorkflowState.retrieved_info"
    },
    {
        "node_type": "ReasoningNode",
        "function": "Generate comments, issue descriptions, shopping messages, Reddit posts, etc. based on the summary",
        "privacy_level": "High | Medium | Low",
        "node_input": "WorkflowState",
        "node_output": "WorkflowState.generated_text"
    },
    {
        "node_type": "ReviewNode",
        "function": "Review generated text for sensitive words and modify if necessary",
        "privacy_level": "High | Medium | Low",
        "node_input": "WorkflowState",
        "node_output": "WorkflowState.reviewed_text"
    },
    {
        "node_type": "NavigateNode",
        "function": "Navigate to the final page which is relative to the task",
        "node_input": "WorkflowState",
        "node_output": "WorkflowState"
    },
    {
        "node_type": "WriteNode",
        "function": "Type information to the corresponding place",
        "node_input": "WorkflowState",
        "node_output": "WorkflowState"
    },
    {
        "node_type": "PostNode",
        "function": "Post or submit the content",
        "node_input": "WorkflowState",
        "node_output": "WorkflowState"
    },
    {
        "node_type": "VerifyNode",
        "function": "Verify the output of the previous nodes and task completion",
        "privacy_level": "High | Medium | Low",
        "node_input": "WorkflowState",
        "node_output": "WorkflowState.verification_result"
    },
]