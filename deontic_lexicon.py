#!/usr/bin/env python3
"""
Deontiline leksikon — TEEMA-SÕLTUMATU deontilise sõnavara keskne allikas.

PÕHIMÕTE (universaalsus): see moodul sisaldab AINULT seda, mis on teema-
invariantne — *kuidas* inglise keel kodeerib norme (kohustus/luba/keeld/
vabastus). Sama sõnavara kehtib üürilepingus, meditsiinis, liikluses, spordis.
Siin EI ole ühtegi teema-/domeenisõna (EPA, "discharge", "submit form" jne) —
need tuvastatakse igal tekstil eraldi süntaksi (nsubj/dobj/xcomp) + WordNet-
elususe kaudu deontic_extractor.py-s.

PÄRITOLU (reprodutseeritav, mitte "käsitsi välja mõeldud"):
  - MODALS: inglise modaalide SULETUD klass (referentsgrammatika, nt Quirk/CGEL).
    Konstruktsiooni järgi ammendav — uusi deontilisi modaale ei teki.
  - Leksikaalsed verbid: seeditud FrameNet 1.7 deontika-freimidest + WordNet
    sense-spetsiifilisest laiendusest, seejärel POLAARSUS käsitsi kontrollitud
    (üks kord). Genereerimise allikas dokumenteeritud iga rühma kohal.
    Polüseemia-riskid teadlikult VÄLJAS (nt 'sanction'=luba+karistus,
    'bind'=köida, 'charge'=tasu, 'restrict'=piira≠täiskeeld, 'enjoin'=mõlemat
    polaarsust). Katvus tuleb allikast, puhtus ühekordsest kureerimisest.

Külmutatud: FrameNet/WordNet on AVASTUSTÖÖRIIST (offline), MITTE runtime-
sõltuvus — loendid on väikesed ja suletud, ei pärita jooksu ajal.
"""

# ============================================================
# 1) MODAALID — suletud grammatiline klass (modaalverbid + perifrastilised)
#    Vorm -> deontiline jõud. Pikemad mustrid sobitatakse enne lühemaid
#    ('must not' enne 'must'); vt deontic_extractor.DEONTIC_RE.
# ============================================================
MODALS = {
    # Obligation
    "must": "obligation",
    "shall": "obligation",
    "is required to": "obligation",
    "are required to": "obligation",
    "is obligated to": "obligation",
    "are obligated to": "obligation",
    "has to": "obligation",
    "have to": "obligation",
    "need to": "obligation",
    "needs to": "obligation",
    "is responsible for": "obligation",
    "are responsible for": "obligation",

    # Permission
    # NB: 'can' EI ole loa-trigger — inglise keeles valdavalt VÕIMEKUS/võime
    # ('mold can cause', 'you can reduce risk'), mitte deontiline luba. Süntaks ei
    # erista luba-can vs võimekus-can (identne struktuur). Regulatiivne luba = 'may'.
    # SÜMMEETRILISELT: 'cannot'/'can't' EI ole keelu-trigger — valdavalt VÕIMETUS/
    # võimatus/lahtiütlus ('you can't see it', 'EPA cannot attest', 'cannot be
    # relied upon'), mitte keeld. 48% keeldudest tuli sellest, peaaegu kõik valed
    # (võimetus -> 'must not'). Regulatiivne keeld = must not/shall not/may not/
    # prohibited/not allowed. (Vt 26.06.2026 leid.)
    "may": "permission",
    "is allowed to": "permission",
    "are allowed to": "permission",
    "is permitted to": "permission",
    "are permitted to": "permission",
    "is eligible to": "permission",
    "are eligible to": "permission",
    "is authorized to": "permission",

    # Prohibition
    "must not": "prohibition",
    "shall not": "prohibition",
    "may not": "prohibition",
    # NB: 'cannot'/'can't' EEMALDATUD (valdavalt võimetus, mitte keeld — vt kommentaar ülal)
    "is prohibited from": "prohibition",
    "are prohibited from": "prohibition",
    "is not allowed to": "prohibition",
    "is not permitted to": "prohibition",
    # Negated ``should`` carries weak prohibitive force.  Keep the source
    # modal in ``modal`` but classify its polarity as prohibition instead of
    # treating it as a positive recommendation.
    "should never": "prohibition",
    "should not": "prohibition",

    # Recommendation
    "should": "recommendation",
    "is encouraged to": "recommendation",
    "are encouraged to": "recommendation",
    "is recommended to": "recommendation",

    # Exemption
    "is exempt from": "exemption",
    "are exempt from": "exemption",
    "is not required to": "exemption",
    "are not required to": "exemption",
    "is not subject to": "exemption",
    "are not subject to": "exemption",
    "need not": "exemption",
    "needs not": "exemption",
}

# ============================================================
# 2) LEKSIKAALSED DEONTILISED VERBID (modaalita norm) — jõu kaupa
#    Seeditud FrameNetist + WordNetist, polaarsus käsitsi kontrollitud.
# ============================================================

# KOHUSTUS: 'X requires/compels Y to ...'
#   Allikas: FrameNet {Imposing_obligation, Required_event, Have_as_requirement}
#            + WordNet {require.v.02, compel.v.01, oblige.v.02, mandate.v.01}.
#   Välja: bind/charge/commit/pledge (polüseemia), need/must/shall (= MODALS),
#          enjoin (polaarsus-ambiguusne: 'enjoin to'=kohustus / 'enjoin from'=keeld),
#          order (tugev polüseemia: järjestus/tellimus).
OBLIGATION_VERBS = {"require", "mandate", "oblige", "obligate", "compel", "demand"}

# KEELD: 'X prohibits Y from ...'
#   Allikas: FrameNet {Prohibiting_or_licensing, Deny_or_grant_permission}
#            (LUBA-pooluse verbid eemaldatud!) + WordNet {forbid.v.01, prohibit.v.01}.
#   Välja: sanction (luba+karistus), restrict (piira≠täiskeeld), veto/nix (kitsas).
PROHIBITION_VERBS = {"prohibit", "forbid", "ban", "bar",
                     "outlaw", "proscribe", "disallow", "interdict"}

# LUBA: 'X permits Y to ...'  (leksikaalne; lisaks MODALS may/can)
#   Allikas: FrameNet {Prohibiting_or_licensing, Deny_or_grant_permission}
#            (KEELD-pooluse verbid eemaldatud!) + WordNet {permit.v.01, authorize.v.01}.
#   Välja: approve (endorse), clear/let/pass (polüseemia), sanction (ambiguusne).
PERMISSION_VERBS = {"permit", "allow", "authorize", "authorise", "entitle"}

# VABASTUS: 'X exempts Y from ...'
#   Allikas: WordNet {exempt.v.01, excuse.v.02, waive.v.01}.
#   Välja: release/free/liberate/relieve (polüseemia), relinquish/forgo
#          (= õigusest loobumine, mitte vabastamine).
EXEMPTION_VERBS = {"exempt", "excuse", "waive"}

# Modaalita ekstraktsioonis (Method 3) praegu kasutusel kohustus + keeld.
# Luba/vabastus leksikaalverbid on leksikoni TÄIELIKKUSE jaoks (tulevikuks).
MODALLESS_VERBS = OBLIGATION_VERBS | PROHIBITION_VERBS

# ============================================================
# 3) VASTAVUS / RIKKUMINE (BOONUS — pole veel ekstraktsioonis kasutusel)
#    Allikas: FrameNet Compliance. Kasulik hiljem normi-vastavuse hindamiseks.
# ============================================================
COMPLIANCE_VERBS = {"comply", "adhere", "conform", "obey", "observe",
                    "abide", "follow", "honor"}
VIOLATION_VERBS = {"violate", "breach", "contravene", "circumvent",
                   "transgress", "disobey", "flout", "break"}

# ============================================================
# Pöördkaart: verb -> deontiline jõud (mugavus)
# ============================================================
VERB_FORCE = {}
for _vs, _force in ((OBLIGATION_VERBS, "obligation"),
                    (PROHIBITION_VERBS, "prohibition"),
                    (PERMISSION_VERBS, "permission"),
                    (EXEMPTION_VERBS, "exemption")):
    for _v in _vs:
        VERB_FORCE[_v] = _force
