from collections.abc import Mapping


def evaluate_eligibility(classification: Mapping) -> str:
    category = str(classification.get("category", "")).lower()
    if category != "internship":
        return "eligible"
    if classification.get("located_in_kerala") is True:
        return "eligible"
    if classification.get("is_remote") is True:
        if classification.get("compensation") == "paid" and classification.get("open_to_kerala") is True:
            return "eligible"
        if classification.get("compensation") == "unpaid" or classification.get("open_to_kerala") is False:
            return "ineligible"
        return "unclear"
    if classification.get("location"):
        return "ineligible"
    return "unclear"


def score_cv(classification: Mapping, profile: Mapping, cv_name: str = "") -> dict:
    required = {str(skill).lower() for skill in classification.get("required_skills", [])}
    profile_skills = {str(skill).lower() for skill in profile.get("skills", [])}
    matching = sorted(required & profile_skills)
    missing = sorted(required - profile_skills)
    skill_score = 100 if not required else round(100 * len(matching) / len(required))
    role_score = 100 if classification.get("actionable") else 0
    assessment = next(
        (row for row in classification.get("cv_assessments", []) if row.get("cv_name") == cv_name),
        None,
    )
    experience_score = _bounded_score(assessment.get("experience_relevance")) if assessment else 60
    project_score = _bounded_score(assessment.get("project_relevance")) if assessment else min(100, 40 + 10 * len(profile.get("projects", [])))
    value = classification.get("compensation")
    value_score = 75 if value in {"paid", "negotiable"} else 45 if value == "unspecified" else 20
    location_score = 100 if classification.get("eligibility") == "eligible" else 0
    # Skill fit is the strongest signal; pay affects the result but cannot dominate it.
    score = round(
        0.35 * skill_score
        + 0.15 * role_score
        + 0.15 * experience_score
        + 0.10 * project_score
        + 0.10 * value_score
        + 0.15 * location_score
    )
    evidence = assessment.get("explanation", "") if assessment else ""
    explanation = (
        f"Matches {len(matching)} of {len(required)} listed skills; "
        f"opportunity eligibility is {classification.get('eligibility', 'unclear')}."
    )
    if evidence:
        explanation += " " + str(evidence)
    return {
        "score": score,
        "matching_skills": matching,
        "missing_skills": missing,
        "eligibility": classification.get("eligibility", "unclear"),
        "explanation": explanation,
    }


def _bounded_score(value) -> int:
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return 50


def choose_best_cv(classification: Mapping, profiles: list[dict]) -> tuple[dict | None, dict | None]:
    best_profile = None
    best_match = None
    for profile in profiles:
        result = score_cv(classification, profile["profile"], profile["name"])
        if best_match is None or result["score"] > best_match["score"]:
            best_profile, best_match = profile, result
    return best_profile, best_match

