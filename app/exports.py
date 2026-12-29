"""Exports : pack Excel multi-onglets, synthèse PDF, brouillard importable Sage (CSV)."""
from __future__ import annotations

import csv
import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEAD = PatternFill("solid", fgColor="1F3A5F")
HFONT = Font(color="FFFFFF", bold=True)


def _num(v):
    if isinstance(v, str):
        try:
            if v.replace(".", "", 1).replace("-", "", 1).isdigit():
                return float(Decimal(v))
        except Exception:
            pass
    return v


def _sheet(wb, title, headers, rows, money_cols=()):
    ws = wb.create_sheet(title[:31])
    ws.append(headers)
    for c in ws[1]:
        c.fill, c.font = HEAD, HFONT
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append([_num(x) if i in money_cols else x for i, x in enumerate(r)])
    for i in money_cols:
        for cell in ws.iter_cols(min_col=i + 1, max_col=i + 1, min_row=2):
            for c in cell:
                c.number_format = '#,##0.00'
    for i, h in enumerate(headers, 1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:300] if i - 1 < len(r)]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, width))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def excel_pack(view: dict, audit_rows: list[dict]) -> bytes:
    res = view["resultat"]
    k = res.get("kpis", {})
    wb = Workbook()
    ws = wb.active
    ws.title = "Synthèse"
    ws.append([f"AkalimAudit — {view['entite']['code']} — {view['dossier']['label']}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Période {view['dossier']['start']} → {view['dossier']['end']} — analyse du {view['dossier']['last_run']} — règles {view['dossier']['rules_version']}"])
    ws.append([])
    for lab, key in (("Écritures analysées", "ecritures_analysees"), ("Solde banque (GL 514x)", "solde_banque_gl"),
                     ("Solde relevé", "solde_releve"), ("Écart banque", "ecart_banque"), ("Anomalies TVA", "anomalies_tva"),
                     ("Factures fournisseurs hors délai", "retards_fournisseurs"), ("Amende Loi 69-21 estimée", "amende_6921"),
                     ("Créances clients échues", "creances_echues"), ("Chiffre d'affaires HT", "chiffre_affaires"),
                     ("Résultat provisoire avant impôt", "resultat_provisoire"), ("Trésorerie projetée 30 j", "tresorerie_30j"),
                     ("Indice de complétude (%)", "completude"), ("Statut", "badge")):
        ws.append([lab, _num(k.get(key))])
    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 22
    ws.append([])
    ws.append(["Checklist"])
    for s in view["checklist"]:
        ws.append([f"{s['step']}. {s['label']}", s["statut"], s.get("updated_by") or "", s.get("commentaire") or ""])

    _sheet(wb, "Anomalies", ["Catégorie", "Contrôle", "Criticité", "Code", "Constat", "Que faire", "Statut", "Justification", "Commentaire vérificateur"],
           [[a["categorie"], a.get("titre", ""), a["criticite"], a["code"], a["message"], a.get("que_faire", ""), a["statut"], a.get("justification") or "", a.get("commentaire_verif") or ""]
            for a in view["anomalies"]])
    tv = res.get("tva_mensuelle", [])
    cols = sorted({c for m in tv for c in m if c != "mois"})
    _sheet(wb, "TVA mensuelle", ["Mois"] + cols, [[m["mois"]] + [m.get(c, "0") for c in cols] for m in tv], money_cols=range(1, len(cols) + 1))
    for side in ("fournisseurs", "clients"):
        rows = res.get("loi6921", {}).get(side, {}).get("rows", [])
        _sheet(wb, f"Loi 69-21 {side}",
               ["Compte", "Tiers", "Libellé", "Date facture", "Échéance", "Base échéance", "TTC", "Réglé", "Reste", "Dernier règlement",
                "Jours retard", "Mois retard", "Réglé hors délai", "Amende", "Statut", "Lettrage"],
               [[r["compte"], r["tiers"], r["libelle"], r["date_facture"], r["echeance"], r["base_echeance"], r["ttc"], r["regle"], r["reste"],
                 r["dernier_reglement"], r["jours_retard"], r["mois_retard"], r["montant_regle_hors_delai"], r["amende_totale"], r["statut"], r["lettrage"]]
                for r in rows], money_cols=(6, 7, 8, 12, 13))
    rec = res.get("rapprochement")
    if rec:
        _sheet(wb, "Rapprochement", ["Date", "Libellé banque", "Montant", "Statut"],
               [[b["date_operation"], b["libelle"], b["montant"], b["statut"]] for b in rec["bank_rows"]], money_cols=(2,))
        _sheet(wb, "GL non rapproché", ["Date", "Journal", "Pièce", "Libellé", "Montant"],
               [[g["date"], g["journal"], g["piece"], g["libelle"], g["montant"]] for g in rec["gl_unmatched"]], money_cols=(4,))
    dt = res.get("declaration_tva", {}).get("mois", [])
    _sheet(wb, "Déclaration TVA", ["Mois", "TVA exigible", "TVA déductible", "dont import", "Crédit reporté", "TVA due recalculée", "Crédit recalculé",
                                    "TVA due comptabilisée", "Crédit comptabilisé", "TVA due déclarée", "Crédit déclaré", "Écart vs OD", "Écart vs déclaré"],
           [[m["mois"], m["tva_exigible"], m["tva_deductible"], m["dont_import"], m["credit_reporte"], m["tva_due_theorique"], m["credit_theorique"],
             m["tva_due_comptabilisee"], m["credit_comptabilise"], m.get("tva_due_declaree"), m.get("credit_declare"), m.get("ecart_comptabilise"), m.get("ecart_declare")] for m in dt],
           money_cols=range(1, 13))
    bm = [[g["compte"], m["mois"], m["gl_encaissements"], m["releve_encaissements"], m["gl_decaissements"], m["releve_decaissements"], m["gl_solde_fin"], m["releve_solde_fin"], m["ecart_solde"], m["statut"]]
          for g in res.get("banque_mensuelle", {}).get("comptes", []) for m in g["mois"]]
    _sheet(wb, "Rapprochement mensuel", ["Compte", "Mois", "Encaissements GL", "Encaissements relevé", "Décaissements GL", "Décaissements relevé", "Solde fin GL", "Solde fin relevé", "Écart solde", "Statut"],
           bm, money_cols=range(2, 9))
    _sheet(wb, "Paie et charges sociales", ["Organisme", "Mois", "Montant", "Échéance", "Dernier paiement", "Reste", "Jours de retard", "Statut"],
           [[r["code"], r["mois"], r["montant"], r["echeance"], r["dernier_paiement"], r["reste"], r["jours_retard"], r["statut"]] for r in res.get("social", {}).get("rows", [])],
           money_cols=(2, 5))
    eff = [[side, e["tiers"], e["libelle"], e["emission"], e["denouement"], e["jours_circulation"], e["montant"], e["statut"]]
           for side in ("fournisseurs", "clients") for e in res.get("loi6921", {}).get(side, {}).get("effets", [])]
    _sheet(wb, "Effets LCN", ["Sens", "Tiers", "Libellé", "Remise", "Débit banque", "Jours", "Montant", "Statut"], eff, money_cols=(6,))
    _sheet(wb, "Brouillard", ["Date", "Journal", "Libellé", "Compte", "Débit", "Crédit", "Confiance", "Statut", "Justification"],
           [[d["date"], d["journal"], d["libelle"], l["compte"], l["debit"], l["credit"], d["confiance"], d["statut"], d["justification"]]
            for d in view["brouillard"] for l in d["lignes"]], money_cols=(4, 5))
    cpc = res.get("cpc", {})
    _sheet(wb, "CPC provisoire", ["Rubrique", "Grand Livre", "Estimations", "Total"],
           [[r["libelle"], r["grand_livre"], r["estimation"], r["total"]] for r in cpc.get("rubriques", [])] +
           [[k.replace("_", " ").capitalize(), "", "", v] for k, v in cpc.get("resultats", {}).items()], money_cols=(1, 2, 3))
    tr = res.get("tresorerie", {})
    _sheet(wb, "Trésorerie", ["Horizon", "Date", "Solde départ", "Encaissements", "Décaissements", "Estimations", "Solde projeté"],
           [[h["horizon"], h["date"], h["solde_depart"], h["encaissements_attendus"], h["decaissements_prevus"], h["estimations"], h["solde_projete"]]
            for h in tr.get("horizons", [])], money_cols=(2, 3, 4, 5, 6))
    _sheet(wb, "Estimations", ["Type", "Libellé", "Compte", "Montant", "Date", "Expiration", "Statut", "Créé par"],
           [[e["type"], e["libelle"], e["compte"], e["montant"], e["date"], e["expiration"], e["statut"], e["created_by"]] for e in view["estimations"]],
           money_cols=(3,))
    for side, ech in (view.get("echeanciers") or {}).items():
        _sheet(wb, f"Échéancier {side}", ["Échéance", "Compte", "Tiers", "Facture", "TTC", "Reste dû", "Jours", "Tranche", "Dernière relance", "Rappel dû"],
               [[i["echeance"], i["compte"], i["tiers"], i["libelle"], i["ttc"], i["reste"], i["jours"], i["tranche"], i["derniere_relance"] or "",
                 "oui" if i["rappel_du"] else ""] for i in ech["factures"]], money_cols=(4, 5))
    _sheet(wb, "Journal d'audit", ["Horodatage", "Utilisateur", "Rôle", "Action", "Objet", "Avant", "Après"],
           [[a["ts"], a["username"], a["role"], a["action"], f"{a['object_type']} {a['object_id']}", (a["before_json"] or "")[:500], (a["after_json"] or "")[:500]]
            for a in audit_rows])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def draft_csv(view: dict) -> bytes:
    """Format d'import Sage 100 (paramétrable dans Sage : Fichier > Format import/export)."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Journal", "Date", "Compte", "Piece", "Libelle", "Debit", "Credit"])
    n = 0
    for d in view["brouillard"]:
        if d["statut"] != "Validé":
            continue
        n += 1
        dt = d["date"][8:10] + d["date"][5:7] + d["date"][2:4]
        for l in d["lignes"]:
            w.writerow([d["journal"], dt, l["compte"], f"BR{n:04d}", d["libelle"], l["debit"].replace(".", ","), l["credit"].replace(".", ",")])
    return buf.getvalue().encode("cp1252", errors="replace")


def pdf_summary(view: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    res, k = view["resultat"], view["resultat"].get("kpis", {})
    ss = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    el = [Paragraph(f"AkalimAudit — synthèse {view['entite']['code']}", ss["Title"]),
          Paragraph(f"{view['dossier']['label']} · période {view['dossier']['start']} → {view['dossier']['end']} · analyse {view['dossier']['last_run']}", ss["Normal"]),
          Spacer(1, 10)]

    def tbl(data, widths=None):
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9D2DD")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t
    fm = lambda v: "" if v in (None, "") else f"{Decimal(str(v)):,.2f}".replace(",", " ").replace(".", ",")
    el.append(tbl([["Indicateur", "Valeur"],
                   ["Indice de complétude", f"{k.get('completude')} % — {k.get('badge')}"],
                   ["Solde banque GL / relevé", f"{fm(k.get('solde_banque_gl'))} / {fm(k.get('solde_releve')) or 'n.d.'}"],
                   ["Anomalies (élevées / moyennes / faibles)", " / ".join(str(k.get('anomalies_par_criticite', {}).get(c, 0)) for c in ("Élevée", "Moyenne", "Faible"))],
                   ["Amende Loi 69-21 estimée", fm(k.get("amende_6921")) + " DH"],
                   ["Créances clients échues", fm(k.get("creances_echues")) + " DH"],
                   ["Chiffre d'affaires HT", fm(k.get("chiffre_affaires")) + " DH"],
                   ["Résultat provisoire avant impôt", fm(k.get("resultat_provisoire")) + " DH"],
                   ["Trésorerie projetée à 30 jours", fm(k.get("tresorerie_30j")) + " DH"]], [9 * cm, 8 * cm]))
    el += [Spacer(1, 12), Paragraph("Anomalies prioritaires", ss["Heading2"])]
    top = [a for a in view["anomalies"] if a["criticite"] == "Élevée"][:25]
    el.append(tbl([["Catégorie", "Anomalie", "Statut"]] +
                  ([[a["categorie"], Paragraph(a["message"], ss["BodyText"]), a["statut"]] for a in top] or [["—", "Aucune", ""]]),
                  [2.6 * cm, 11.4 * cm, 3.4 * cm]))
    el += [Spacer(1, 12), Paragraph("Checklist de clôture", ss["Heading2"])]
    el.append(tbl([["Étape", "Statut", "Par"]] + [[f"{s['step']}. {s['label']}", s["statut"], s.get("updated_by") or ""] for s in view["checklist"]],
                  [9 * cm, 4 * cm, 4.4 * cm]))
    el += [Spacer(1, 10), Paragraph("Calculs produits par le moteur déterministe (aucun montant calculé par IA). "
                                    "Situation provisoire indicative — distinguer Grand Livre / Relevé / Estimations.", ss["Italic"])]
    doc.build(el)
    return buf.getvalue()


def tva_verifiee_xlsx(view: dict) -> bytes:
    """Analyse TVA rectifiée : synthèse par période, lignes de l'équipe contrôlées, oublis relevés au Grand Livre."""
    T = (view.get("resultat") or {}).get("tva_verifiee") or {}
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, "Synthèse rectifiée",
           ["Période", "Fichiers équipe", "Exigible GL", "Déductible GL", "Exigible équipe", "Déductible équipe",
            "Rejets déductible", "Rejets exigible", "Oublis déductible", "Oublis exigible", "Exigible rectifiée",
            "Déductible rectifiée", "Crédit antérieur", "TVA due rectifiée", "Crédit rectifié", "Référence",
            "TVA due déclarée", "Crédit déclaré", "Régularisation", "Statut"],
           [[p["libelle"], ", ".join(p["fichiers"]), p["gl"]["exigible"], p["gl"]["deductible"], p["equipe"]["exigible"],
             p["equipe"]["deductible"], p["rejets"]["deductible"], p["rejets"]["exigible"], p["oublis"]["deductible"],
             p["oublis"]["exigible"], p["rectifie"]["exigible"], p["rectifie"]["deductible"], p["rectifie"]["credit_anterieur"],
             p["rectifie"]["tva_due"], p["rectifie"]["credit"], p["reference"]["source"], p["reference"]["tva_due"],
             p["reference"]["credit"], p["regularisation"], p["statut"]] for p in T.get("periodes", [])],
           money_cols=tuple(range(2, 15)) + (16, 17, 18))
    _sheet(wb, "Lignes contrôlées",
           ["Période", "Sens", "Statut", "Motifs", "Tiers", "N° facture", "Date facture", "ICE", "HT", "Taux %", "TVA", "TTC",
            "Mode", "Date paiement", "Écriture GL", "Fichier", "Onglet", "Ligne"],
           [[l["periode"], "Déduction" if l["sens"] == "DED" else "Encaissement", l["statut"], " ; ".join(l["motifs"]),
             l["tiers"], l["numero"], l["date_facture"], l["ice"], l["ht"], l["taux"], l["tva"], l["ttc"], l["mode"],
             l["date_reglement"], l["gl"] or "", l.get("fichier", ""), l["onglet"], l["ligne"]] for l in T.get("lignes", [])],
           money_cols=(8, 9, 10, 11))
    _sheet(wb, "Oublis (Grand Livre)",
           ["Période", "Sens", "Date", "Tiers", "Compte", "Pièce", "Libellé", "Montant payé / encaissé", "TVA"],
           [[o["periode"], "Déduction" if o["sens"] == "DED" else "Encaissement", o["date"], o["tiers"], o["compte"],
             o["piece"], o["libelle"], o["montant_paye"], o["tva"]] for o in T.get("oublis", [])],
           money_cols=(7, 8))
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
