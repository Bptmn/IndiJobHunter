"""The onboarding's steps, which the profile's store keeps until the onboarding ends.

Once the profile is saved, the step the user is on is kept with it, so a reload or another page
brings them back to it (docs/interface.md, the Onboarding page); none is kept once it ended.
"""

from typing import Literal

# The steps, in their order: the profile (its own page once saved), the search criteria, the
# keywords, the sources, then the first run.
OnboardingStep = Literal["profile", "criteria", "keywords", "sources", "first_run"]
# Where the onboarding goes once the profile is saved.
STEP_AFTER_THE_PROFILE: OnboardingStep = "criteria"
