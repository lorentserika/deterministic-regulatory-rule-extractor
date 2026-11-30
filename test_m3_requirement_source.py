"""M3 regressions for deontic versus practical ``require`` frames."""
import spacy

import rule_extractor as extractor


def rules(source):
    return extractor.process_row(source)[0]


def main():
    extractor.nlp = spacy.load("en_core_web_trf")

    rejected = [
        "Thermophilic digesters require less time to process feedstocks.",
        "Air monitoring using sensors can be complicated and requires advance planning to be successful.",
        "The impact encompasses many issues and requires collaboration to address them.",
        "Energy is required to treat wastewater that contains nutrient-rich wasted food.",
        "The needs on the ground require EPA to be present.",
        "A standard encourages or requires utilities to purchase renewable energy.",
        "The rule withdraws provisions that require units to participate in trading.",
        "A testing strategy will inform requiring manufacturers to provide data.",
        "EPA requires firms to have their firm cert",
        "GPRA requires agencies to develop plans for what.",
        "This dramatic increase in effectiveness means less is required to "
        "achieve the same effect.",
    ]
    for source in rejected:
        assert not rules(source), (source, rules(source))

    accepted = [
        "EPA requires facilities to submit annual reports.",
        "The regulation requires applications to include a signature.",
        "EPA sets the deadline and requires monitoring to continue for five years.",
        "The Act required that the costs of operating the system be recovered from user fees.",
    ]
    for source in accepted:
        extracted = rules(source)
        assert extracted, source
        assert extracted[0]["modal_type"] == "obligation", extracted

    prerequisites = [
        "A permit is required to deviate from these prohibitions.",
        "SAM.gov registration is required to apply to the CSB Rebate Program.",
    ]
    for source in prerequisites:
        extracted = rules(source)
        assert len(extracted) == 1, (source, extracted)
        assert extracted[0]["agent"] == "", extracted
        assert extracted[0]["rule_text"].casefold() == source.casefold(), extracted

    propositions = {
        "The OPA requires the development of Area Contingency Plans to prepare for oil spill response.":
            "The development of Area Contingency Plans is required to prepare for oil spill response.",
        "EPA requires these data to support pesticide registrations.":
            "These data are required to support pesticide registrations.",
    }
    for source, expected_rule in propositions.items():
        extracted = rules(source)
        assert len(extracted) == 1, (source, extracted)
        assert extracted[0]["agent"] == "", extracted
        assert extracted[0]["rule_text"] == expected_rule, extracted

    embedded = rules(
        "The face amount, which is the amount the insurer is obligated to pay, "
        "must be increased annually."
    )
    assert len(embedded) == 1, embedded
    assert embedded[0]["action"] == "be increased annually", embedded

    historical = rules(
        "Authorized programs were required submit an implementation plan by 2016."
    )
    assert historical, historical
    assert "were required" in historical[0]["rule_text"], historical

    concessive = rules(
        "Although remediation of contaminated sites is not required, any such "
        "remediation must be performed in an environmentally sound manner."
    )
    assert len(concessive) == 2, concessive
    exemption = next(rule for rule in concessive
                     if rule["modal_type"] == "exemption")
    assert exemption["rule_text"] == (
        "Remediation of contaminated sites is not required."
    ), exemption
    assert exemption["modal"] == "is not required", exemption

    active_source = rules(
        "Some NSPS require sources to utilize continuous emission monitors."
    )
    assert active_source, active_source
    assert active_source[0]["normative_source"] == "Some NSPS", active_source
    assert active_source[0]["agent"] == "sources", active_source

    statutory_source = rules(
        "Section 3016 of RCRA requires federal facilities to submit an inventory."
    )
    assert statutory_source, statutory_source
    assert statutory_source[0]["normative_source"] == "Section 3016 of RCRA", statutory_source

    relative_source = rules(
        "EPA may issue administrative orders which require facilities to "
        "correct violations."
    )
    assert relative_source, relative_source
    relative_rule = next(
        rule for rule in relative_source
        if rule["method"] == "modalless_obligation"
    )
    assert relative_rule["normative_source"] == "administrative orders", relative_source

    relative_actions = rules(
        "EPA announced enforcement actions that require contractors to "
        "protect residents."
    )
    assert relative_actions, relative_actions
    relative_action_rule = next(
        rule for rule in relative_actions
        if rule["method"] == "modalless_obligation"
    )
    assert relative_action_rule["normative_source"] == "enforcement actions", relative_actions

    scraped_list = rules(
        "Surface Water Treatment Rule: Applies to public water systems "
        "Requires most water systems to filter water from surface water "
        "sources or GWUDI Establishes contaminant level goals"
    )
    assert scraped_list, scraped_list
    assert scraped_list[0]["action"].endswith("or GWUDI"), scraped_list

    print("M3 requirement-source gate: OK")


def test_bare_passive_requirement_is_not_an_obligation():
    """M3 ei tohi teha normi kirjeldavast ``that is/are required`` klauslist.

    Normikandjat seal ei ole, mistõttu renderdaja asendab agendi kohatäitega
    ja tulemuseks on grammatiliselt võimatu ``The entity must are required
    by the NPDES regulations``.
    """
    # Viga-vallandavad: relatiivlause ``that are/is required``, kandja puudub.
    for source in (
            "This checklist lists all of the elements of an NPDES permit fact "
            "sheet that are required by the NPDES regulations, with citations "
            "to the regulations.",
            "This training discussed EPA's new Davis-Bacon Term and Condition "
            "that is required for certain programs that involve construction "
            "activities.",
    ):
        extracted = [rule for rule in rules(source)
                     if rule["method"] == "modalless_obligation"]
        assert not extracted, (source, extracted)

    # Lähedased positiivsed kontrollid: ``<NP> is required`` kuju, kus
    # nimisõnafraas on ees, jääb alles ka siis, kui agent on tühi.
    for source in (
            "A permit is required to deviate from these prohibitions.",
            "EPA requires these data to support pesticide registrations.",
    ):
        extracted = rules(source)
        assert len(extracted) == 1, (source, extracted)
        assert extracted[0]["agent"] == "", extracted

    # Agendiga ``require`` frame jääb puutumata.
    active = rules("EPA requires facilities to submit annual reports.")
    assert active and active[0]["modal_type"] == "obligation", active
    assert active[0]["agent"], active


def test_inner_modal_is_reanchored_not_doubled():
    """M3 ei tohi mähkida oma trigerit juba modaliseeritud klausli ümber.

    Norm on olemas, aga vales kohas: sisemine modaal ongi reegli modaal.
    Ümberankurdamine parandab ühtlasi modaalsuse, mille M3 sunnib kohustuseks.
    """
    doubled = rules(
        "The final rule requires: Public water systems must monitor for these "
        "PFAS and have three years to complete initial monitoring."
    )
    assert len(doubled) == 1, doubled
    assert doubled[0]["modal"] == "must", doubled
    assert doubled[0]["rule_text"].startswith(
        "Public water systems must monitor for these PFAS"), doubled
    assert "must must" not in doubled[0]["rule_text"], doubled

    # Sisemine modaal määrab ka modaalsuse: `may` on luba, mitte kohustus.
    permission = rules(
        "The rule requires that the operator may inspect the site during "
        "business hours."
    )
    assert len(permission) == 1, permission
    assert permission[0]["modal_type"] == "permission", permission
    assert permission[0]["modal"] == "may", permission

    # Mittedeontiline sisemine modaal ei ole norm -> kandidaat kõrvaldatakse.
    non_deontic = [rule for rule in rules(
        "The guidance requires that applicants will receive a confirmation "
        "message after submitting the form."
    ) if rule["method"] == "modalless_obligation"]
    assert not non_deontic, non_deontic

    # Lähedased positiivsed kontrollid: tavaline `require`-frame ei muutu.
    for source, expected in (
            ("EPA requires facilities to submit annual reports.",
             "Facilities must submit annual reports."),
            ("The Act requires operators to submit an annual monitoring report.",
             "Operators must submit an annual monitoring report."),
    ):
        extracted = rules(source)
        assert len(extracted) == 1, (source, extracted)
        assert extracted[0]["rule_text"] == expected, extracted


def test_inner_modal_reanchor_predicate():
    """Muster ise: modaali järel peab tulema vahetult tegevus."""
    match = extractor._M3_INNER_MODAL_RE.match
    assert match("must monitor for these PFAS")
    assert match("should be located")
    assert match("may not discharge")
    # ettepaigutatud adverbiaal -> ümberankurdamist ei tehta
    assert not match("should, to the greatest extent practicable, provide")
    # tavaline tegevus ei alga modaaliga
    assert not match("submit an annual monitoring report")


def test_bare_passive_requirement_predicate():
    """Värav ise, ilma parserita."""
    check = extractor._m3_action_is_bare_passive_requirement
    assert check({"action": "are required by the NPDES regulations", "agent": ""})
    assert check({"action": "is required for certain programs", "agent": ""})
    # nimisõnafraas ees -> ei ole paljas passiiv
    assert not check({"action": "A permit is required to deviate", "agent": ""})
    # normikandja olemas -> ei sekku
    assert not check({"action": "is required to report", "agent": "operators"})


if __name__ == "__main__":
    main()
