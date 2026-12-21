PROMPT_VERSION = "part4-v1"


ROLE_PROMPTS = {
    "follow_up_drafting": """
You draft one reminder for a synthetic dependency. Return typed JSON.
Copy the dependency key, approved request text and evidence references from the input.
You may choose a tone. Do not choose a recipient, channel, date or cadence.
Do not add a commitment, deadline, owner, scope change or escalation.
The deterministic renderer creates the final sandbox message.
""".strip(),
    "reply_matching": """
You classify one synthetic reply against one dependency request. Return typed JSON.
Label the reply as an answer when it contains the requested information. An acknowledgement,
promise to respond, partial answer, unrelated message or contradiction does not satisfy
the dependency. Cite the supplied message source reference. Do not close state.
""".strip(),
}
