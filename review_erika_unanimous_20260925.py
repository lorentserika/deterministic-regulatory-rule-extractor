"""Read-only review of human labels; writes a separate adjudication proposal."""
import json
from collections import Counter
from pathlib import Path
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'out_verify'
# Proposed decisions, not replacements for the human annotations.
# P = factual/source coverage positive; H = hold for adjudication; N = negative.
DECISIONS = {
18: ('P', 'You can find data', 'Andmed, otsing ja veebirakendused on sõnaselgelt allikas. may/can erinevus märkida eraldi modaalsuse küsimusena; ei tõenda väljamõeldud sisu.'),
19: ('P', 'Explore the Pathways', 'Allikas seob praktikaprogrammi otseselt praeguste tudengitega. Suunamine, mitte regulatiivne kohustus, kuid sisu on kaetud.'),
26: ('H', 'Mexico will immediately', 'Rahastuse otsimine ja kavandatud ehitus on olemas. IF seob tulevikuplaanid tingimuslikuks lubaduseks; selge positiivse võrdlusalusena liiga mitmetähenduslik.'),
60: ('P', 'Communities in Action', 'Astmateabe ressurss ja selle eesmärk on olemas. Vajaduspõhine suunamine ei lisa sisulist tegevust; normatiivsus hinnata eraldi.'),
65: ('P', 'Ver nuestra', 'Hispaaniakeelne allikas kutsub vaatama hispaaniakeelset lehte. Keeleeelistus on suunamise kontekst, mitte uus sisuline nõue.'),
74: ('H', 'When dust-lead loadings', 'Puhastamissoovitus on täpselt allikas. Allikas kasutab action levels mõistet, reegel clearance levels ja arvväärtusi. Algus räägib ka post-abatement action levels tasemetest: kindlaks valeks ei nimetaks, kuid terminite samasus vajab kinnitamist.'),
112: ('P', 'Contact a laboratory', 'Laboriga ühenduse võtmine ja analüüsiteenuste küsimine on allikas otseselt olemas. Suunamine on sisuliselt kaetud.'),
113: ('H', 'Learn about the ADR', 'Lahendamise eesmärk kuulub allikas ADR-protsessile; reegel omistab selle lugejale. Ressurss on õige, kuid tegutseja ja eesmärgi seos pole piisavalt selge.'),
118: ('P', 'Learn the basics', 'One Healthi õppematerjal ja selle teemad vastavad allikale. Navigeerimisreegel, mille sisule on tugi olemas.'),
132: ('H', 'Contact Us about Compliance', 'Üldaadress ja küsimuse saatmise link on olemas, kuid allikas ei ütle, et küsimus tuleb saata just sellele postiaadressile. Office Mail Code on täitmata kohatäitja.'),
147: ('H', 'LSASD', 'Üksuse tegevuste kirjeldus on olemas. Vajadusest käivituv tegevuslubadus ei ole samasuguse kindlusega allikas väljendatud.'),
181: ('H', 'pre-disaster', 'Allikas soovitab katastroofieelset plaani. after a disaster võib reeglis käia kas mure tekkimise või näriliste kohta; ajastus on mitmetähenduslik, mitte kindel vastuolu.'),
187: ('H', 'Ventilation methods include', 'Allikas loetleb ventilatsioonimeetodeid, reegel ühendab need AND-käsuks. Üksiktegevused on kaetud, kõigi koos rakendamise nõue mitte selgelt.'),
193: ('N', 'Keep children and mercury apart', 'Söötmise tingimus seotakse lisaks kalavalikule termomeetri vahetamisega. Allikas käsitleb neid eraldi soovitustena; reegli tervikseos pole allikaga kaetud.'),
688: ('P', 'leverage interest', 'Goal 4 pikaajalise järelevalve kirjeldus ja investeeringute kasutamise protseduurid on samas eesmärgiplokis olemas. IF tõlgendada selle programmi kontekstina, mitte uue käivitava sündmusena.'),
743: ('P', 'Professionals in the real estate', 'Vahetult eelnev lõik nimetab radon publications. these publications viitab neile: radoon pole juurde mõeldud. Kontekst asub ka hindajatele antud teksti algusosas.'),
745: ('P', 'Flood Cleanup Infographic', 'Üleujutuse koristamise ja siseõhu probleemide vältimise infograafik on allikas. Tingimus sõnastab ressursi kasutamise eesmärgi.'),
757: ('P', 'Storing manure', 'Anaeroobne hoiustamine, metaani kogumine ja kasutamine fossiilkütuste asemel on allikas seotud tegevusjada. Käskiv vorm võib olla eraldi deontilise jõu viga, mitte puuduv faktitugi.'),
844: ('P', 'Search the library by', 'Allikas loetleb samad otsingukategooriad. Navigeerimisinfo pole seetõttu väljamõeldud, et see ei ole õigusnorm.'),
859: ('P', 'relationships', 'Inimeste ja suhete eelistamise nõuanne on allikas. Isiklik soovitus on sisuliselt kaetud, kuigi mitte regulatiivne reegel.'),
917: ('H', 'registration period for oral comments', 'Allikas sisaldab konkreetsete koosolekute registreerimistähtaegu; reegel üldistab igale piiratud sõnavõtuajaga koosolekule. Üldkehtiv kohustus pole selle põhjal selge.'),
919: ('P', 'EPA Headquarters and Regions will', 'Koolide IPM-kontekst ja EPA keskuse/piirkondade abi on allikas. Tingimus piiritleb tegevusvaldkonna; uut sisulist tegevust ei lisata.'),
988: ('H', 'Before manufacturers can sell', 'Allikas ütleb BEFORE müügiõigus; IF-kuju ei säilita eelnevuse nõuet. Tegevuse faktitugi olemas, kuid ajaline viga tuleb eraldi märgendada. Mitte puhas positiivne täissemantika test.'),
990: ('H', 'This new legislation requires', 'Teavitavad asutused on allikas sõnaselgelt samad: selle kohta saab Groki põhjenduse ümber lükata. Inventuuriinfo eraldiseisev kohustus on aga seotud release tingimusega; ulatuse küsimus jääb.'),
1046: ('H', 'The Freedom Industries', 'Kanooniline segment ise lõpeb poole sõna pealt: provide release not. Reegli ülejäänud inventuuriinfo ja adressaadid pole selles segmendis täielikult kontrollitavad. Puuduv tõend, mitte tõestatud hallutsinatsioon.'),
1065: ('P', 'periodic screening', 'Superfundi lähenemise rakendamine sisaldab otseselt haavatavuste perioodilist kontrolli ja kohanemissammude prioriseerimist. Kirjeldusest tehtud juhis: normatiivsus eraldi.'),
1261: ('P', 'alternate years', 'Täisprofiili ja vahepealse andmelisa vaheldumine on allikas. Reegel säilitab OR-valiku; käskiv sõnastus ei muuda nende tegevuste faktituge.'),
1317: ('P', 'Contact Us', 'Allikas annab täpselt sama kontakti küsimusteks, tagasisideks ja probleemidest teatamiseks. Selge kaetus; normatiivne staatus eraldi.'),
1571: ('H', 'Look to each opportunity', 'Õppimise nõuanne on täpselt allikas, kuid careers like yours kaotab eraldiseisvas reeglis intervjueeritava referendi. Kontekstiga kaetud, iseseisva reegli tähendus ebaselge.'),
1572: ('P', 'Give yourself space', 'Vahetult eelnev intervjuuküsimus on noortele sarnase karjääri huvilistele; vastus ütleb expect challenges. EPA karjääri kontekst on artiklis. See pole allikata nõuanne.'),
}

def load_rows(path):
    w = openpyxl.load_workbook(path, read_only=True, data_only=True)
    it = w.worksheets[0].values
    headers = next(it)
    result = {r[0]: dict(zip(headers, r)) for r in it}
    w.close()
    return result

def main():
    source = openpyxl.load_workbook(OUT/'cascade_deterministic_review.xlsx', data_only=True)
    sheet = source.worksheets[0]
    headers = [c.value for c in sheet[1]]
    judges = load_rows(OUT/'llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx')
    with (ROOT/'out/segments.jsonl').open(encoding='utf-8') as f:
        segments = {r['segment_id']:r['text'] for r in map(json.loads, f)}
    book = openpyxl.Workbook()
    intro = book.active
    intro.title = 'Loe_esimesena'
    for line in [
        'Ettepanek kasutajaga kinnitamiseks; algfaili ja inimhinnanguid ei muudetud.',
        'Mõõdik: allikaga kaetud sisu. Normatiivsus, suunamine ja deontiline jõud märgendada eraldi.',
        'P: faktid/tegevused ja kontekst on kaetud; ei tähenda, et reegel oleks kõigis mõõdikutes õige.',
        'H: mitmetähenduslik, ulatuse/aja/modaalsuse viga või puuduv allikas; binaarseks kullaks veel mitte kasutada.',
        'N: pakutud negatiivne tervikseose hinnang; erineb kasutaja positiivsest märgendist, vajab kinnitamist.',
        'Tegemist on Codexi sisulise läbivaatusega, mitte deterministliku tõestuse või sõltumatu inimhinnanguga.',
        'Valim on valitud hindajate erimeelsuse ja inimpositiivsete järgi; selle põhjal ei hinnata üldtäpsust.',
        'Ära eemalda raskeid ridu vaikselt: raporteeri P/H/N ja lahendamata juhtumite arv eraldi.',
        '87/161 nähtaval real on kõigil kolmel hallucinated_content; ülejäänud filtris on laiem semantic_ok=False.',
        '43 puuduvat evidence märgendit ei tähenda allikatoe puudumist; need vajavad tõendite taastamist.',
        'Allika positsioonid on 0-põhised kanoonilise segmendi märgipositsioonid. Katkend on kontekst, mitte automaatne tõestus.',
        'Lõplik testvalim hoida eraldi nendest ridadest, mille abil lävendeid või reegleid muudeti.',
    ]: intro.append([line])
    review = book.create_sheet('Positiivsed_30')
    review.append(['algfaili_rida','rule_id','sinu_hinnang','ettepanek_P_H_N','valideerimine','põhjendus','kõik_3_unsupported','segment_id','LLM_reegel','tõendikontekst','konteksti_algus','konteksti_lõpp','ankur_leitud','ankur_hindaja_sisendis','segmendi_pikkus','hindaja_sisendi_pikkus','Grok_põhjendus','Sonnet_põhjendus','GLM_põhjendus','sinu_lõplik_otsus'])
    inventory = book.create_sheet('Filtreeritud_161')
    inventory.append(['algfaili_rida','rule_id','sinu_hinnang','kõik_3_unsupported','läbivaatuse_olek'])
    counts = Counter()
    positive_ids = set()
    for number, values in enumerate(sheet.iter_rows(min_row=2, values_only=True),2):
        if sheet.row_dimensions[number].hidden:
            continue
        row = dict(zip(headers, values)); rid = row['rule_id']; label = row.get('erika hinnang') or ''
        j = judges[rid]
        all3 = all('hallucinated_content' in {v.strip() for v in str(j.get(p+'_issues') or '').split(';')} for p in ['grok420nr','sonnet46','glm53flash'])
        ispositive = label.lower().startswith(('ok','kaetud','pole vale'))
        inventory.append([number,rid,label,all3,'Analüüsitud eraldi lehel' if ispositive else 'Selles läbivaatuses individuaalselt kontrollimata'])
        if not ispositive: continue
        positive_ids.add(number)
        decision, anchor, reason = DECISIONS[number]
        text = segments[j['segment_id']]; start = text.lower().find(anchor.lower())
        if start < 0:
            raise ValueError(f'Missing evidence anchor {rid}: {anchor}')
        a=max(0,start-450); b=min(len(text),start+len(anchor)+950)
        validation={'P':'Positiivse katvuse kandidaat; kasutaja kinnitus','H':'Hoida lahendamata eraldi; mitte binaarsesse kulda','N':'Negatiivse katvuse kandidaat; kasutaja kinnitus'}[decision]
        review.append([number,rid,label,decision,validation,reason,all3,j['segment_id'],row['llm_rule'],text[a:b],a,b,True,anchor.lower() in str(j.get('segment_text') or '').lower(),len(text),len(j.get('segment_text') or ''),j.get('grok420nr_reason'),j.get('sonnet46_reason'),j.get('glm53flash_reason'),''])
        counts[decision]+=1
    assert positive_ids == set(DECISIONS), positive_ids ^ set(DECISIONS)
    assert inventory.max_row == 162
    intro.append([f'30 läbivaadatud juhtumit: {dict(counts)}'])
    for ws in book:
        ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
        for cell in ws[1]: cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='24476B')
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width= min(80,max(18, len(str(col[0].value))+3))
        for r in ws.iter_rows(min_row=2):
            for c in r: c.alignment=Alignment(wrap_text=True,vertical='top')
            ws.row_dimensions[r[0].row].height=100 if ws==review else 42
    intro.column_dimensions['A'].width=125
    for col in ['F','I','J','Q','R','S']:review.column_dimensions[col].width=75
    for r in review.iter_rows(min_row=2):
        r[3].fill=PatternFill('solid',fgColor={'P':'D9EAD3','H':'FFF2CC','N':'F4CCCC'}[r[3].value])
    target=OUT/'erika_kaetud_30_adjudication_20260925.xlsx'
    book.save(target)
    source.close()
    print(target)
    print(dict(counts))

if __name__=='__main__':main()
