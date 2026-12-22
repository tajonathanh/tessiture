---
type: dpia
created: 2026-10-27
tags: [project, music, rgpd, security]
statut: document interne de l'opérateur (relecture externe facultative)
---

# AIPD allégée et fiche de registre : which one? (dépôt Tessiture)

Brouillon suivant la structure de la méthode PIA de la CNIL (contexte, principes fondamentaux, risques, plan
d'action). Projet personnel : l'opérateur est seul responsable de traitement, aucune relecture n'est obligatoire. Une
relecture externe reste possible à titre de conseil. Rien n'est collecté aujourd'hui (mode aperçu).

## 1. Fiche de registre (art. 30)

| Rubrique | Contenu |
|---|---|
| Traitement | Étude comparative de deux méthodes de recommandation musicale (application web publique) |
| Responsable | L'étudiant opérateur (« which one? (a student project) »), contact publié dans la notice à l'ouverture |
| Finalité | Mesurer laquelle des deux méthodes produit des listes que les gens sauvegardent le plus (protocole pré-enregistré, `docs/preregistration.md`) |
| Base légale | Consentement, art. 6(1)(a). L'application marche sans consentement (« Use without logging ») |
| Personnes | Visiteurs volontaires de l'application, recrutés publiquement |
| Données | Identifiant aléatoire (cookie), date et version du consentement, cohorte d'arrivée, chansons saisies (artiste, titre), listes affichées, pays Apple Music, interactions horodatées, réponses facultatives au questionnaire. **Pas** de nom, e-mail, compte, ni adresse IP stockée |
| Destinataires | L'opérateur seul. Sous-traitants : Render (hébergement, Francfort) et son réseau d'entrée Cloudflare ; Neon (base, eu-central-1) |
| Transferts | Stockage dans l'UE. Render, Cloudflare et Neon sont des sociétés américaines : accès possible au titre du droit américain, encadré par le Data Privacy Framework UE–États-Unis (à vérifier pour chacun) |
| Durée | 12 mois après la dernière activité, suppression automatique ; suppression immédiate sur demande dans l'app |
| Sécurité | Voir `docs/security/threat-model.md` et `asvs.md` |

## 2. Une AIPD est-elle obligatoire ?

Critères du CEPD (lignes directrices WP248), deux ou plus rendent l'AIPD en principe obligatoire :

| Critère | Ici |
|---|---|
| Évaluation ou notation | Faible : les recommandations sont calculées à la volée et ne sont pas un profil conservé de la personne |
| Décision automatisée à effet juridique | Non |
| Surveillance systématique | Non |
| Données sensibles (art. 9) | **Possible indirectement** : des goûts musicaux peuvent suggérer une religion ou une orientation (musique religieuse, etc.). Aucune déduction n'est faite ni stockée |
| Grande échelle | Non (cible : 60 participants) |
| Croisement de données | Non |
| Personnes vulnérables | **Mineurs possibles** : aucune vérification d'âge aujourd'hui |
| Usage innovant | Non |
| Blocage d'un droit ou service | Non (l'app marche sans consentement) |

Conclusion provisoire : au plus un critère et demi, donc probablement pas obligatoire. Cette version allégée est
faite par prudence et parce qu'il s'agit de recherche. C'est l'appréciation de l'opérateur, seul responsable de traitement.

## 3. Principes fondamentaux

- **Minimisation** : pas d'IP, pas de compte, artiste/titre tronqués à 300 caractères, journaux d'accès coupés.
- **Exactitude et droits** : suppression en un clic (effacement complet côté serveur) ; accès, rectification et
  portabilité par e-mail. À prévoir : réponse sous un mois (art. 12(3)).
- **Information** : notice bilingue versionnée ; changer la version oblige à redonner son consentement.
- **Consentement** : libre (l'app fonctionne sans), spécifique, retirable (« Use without logging » le retire).
- **Âge** : en France, un mineur de moins de 15 ans ne peut pas consentir seul à un service de la société de
  l'information (art. 8 RGPD, art. 45 de la loi Informatique et Libertés). Pas de vérification d'âge : risque accepté par l'opérateur, voir le plan d'action.

## 4. Risques pour les personnes

| Risque | Sources | Gravité | Vraisemblance | Mesures |
|---|---|---|---|---|
| Accès illégitime aux données | Fuite de DATABASE_URL, compte Neon/Render/GitHub compromis, injection | Limitée (pseudonymes, pas d'identité) | Limitée | Secrets hors git (gitleaks en CI), rôle applicatif à droits minimaux (`tessiture_rw`), 2FA (à confirmer), requêtes paramétrées |
| Réidentification | Croisement des chansons saisies avec un profil public (Deezer, Last.fm) | Limitée à importante pour une personne visée | Faible | Pas d'identifiant externe stocké ; un lien Deezer n'est pas conservé, seules les chansons le sont |
| Modification non désirée | Attaque sur les données d'étude | Faible pour les personnes ; forte pour le résultat | Moyenne | Contrôles de l'étude : règle anti-robots, test de sensibilité et fragilité (voir modèle de menace) |
| Disparition | Panne Neon, purge erronée | Négligeable pour les personnes | Faible | Restauration point-in-time de Neon ; la purge à 12 mois est testée |

## 5. Plan d'action

| # | Action | Pour qui | État |
|---|---|---|---|
| 1 | Vérification d'âge (15 ans) | opérateur | **écartée le 2026-10-27, risque accepté** : un consentement donné par un mineur de moins de 15 ans ne serait pas valable ; ses données seraient supprimées dès que l'opérateur en a connaissance |
| 2 | Nommer Cloudflare dans la notice, comme réseau d'entrée de Render qui voit les adresses IP | opérateur | fait le 2026-10-27 |
| 3 | Rôle Neon à droits minimaux (`neon-app-role.sql`) | opérateur | fait le 2026-10-27 (`tessiture_rw`) |
| 4 | 2FA sur GitHub, Render, Neon | opérateur | à confirmer |
| 5 | Relecture externe (facultative : projet personnel) | opérateur | facultatif |
| 6 | Procédure de violation de données | opérateur | fait : `breach-runbook.md` |
