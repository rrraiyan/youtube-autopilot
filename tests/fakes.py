class FakeLLM:
    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.prompts: list[str] = []
        self.calls = 0

    def complete(self, prompt: str) -> str:
        self.calls += 1
        self.prompts.append(prompt)
        return self.responses.pop(0)


def NOPIC(issues):
    """The issues without the plain-card note (a run with no stock finder has only cards)."""
    return [i for i in issues if not i.detail.endswith("no fitting picture was left")]
