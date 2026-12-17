"""Every refusal has its own explanation for the member."""

import inspect

import pytest

import bot.core.domain.errors as errors
from bot.adapters.driving.discord.ui.messages import duration_choices, explain

FALLBACK = explain(errors.DomainError())


def every_domain_error() -> list[errors.DomainError]:
    examples = []
    for _, cls in inspect.getmembers(errors, inspect.isclass):
        if issubclass(cls, errors.DomainError) and cls is not errors.DomainError:
            if "__init__" in vars(cls):  # it takes arguments, such as AlreadyHostsChannel's channel ID
                arguments = [1] * len(inspect.signature(cls).parameters)
                examples.append(cls(*arguments))
            else:
                examples.append(cls())
    return examples


@pytest.mark.parametrize("error", every_domain_error(), ids=lambda error: type(error).__name__)
def test_each_refusal_is_explained(error):
    assert explain(error) != FALLBACK


def test_the_lengths_are_listed_in_words():
    assert duration_choices() == "20, 30, 40 or 50 minutes"
    assert duration_choices((30,)) == "30 minutes"


def test_a_late_start_says_how_long_the_host_had():
    assert "2 minutes" in explain(errors.SetupTimeUp())
