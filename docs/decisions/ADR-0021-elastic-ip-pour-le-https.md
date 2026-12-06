# ADR-0021 — Elastic IP pour le nom de domaine et le HTTPS

- Statut : accepté (06/12/2026). Remplace, sur ce seul point, « pas d'Elastic IP »
  dans l'ADR-0020.
- Contexte : la connexion exige HTTPS (cookie de session `Secure`), donc un certificat
  Let's Encrypt lié à un nom de domaine. Sans adresse fixe, l'IPv4 publique de
  l'instance change à chaque démarrage : il faudrait mettre à jour le DNS à chaque
  allumage (zone Route 53 et droit IAM supplémentaire, script au démarrage). Le Free
  Plan se termine le 24/12/2026 : la durée d'usage restante est courte.
- Décision : une Elastic IP associée à l'instance (`enable_elastic_ip`, désactivée par
  défaut, module `compute`). Le domaine pointe une fois pour toutes vers cette adresse.
- Coût : ≈ 3,65 $/mois (0,005 $/h, facturée même instance éteinte), chiffré dans
  `04-cout-aws.md` ; à comparer à 0,50 $/mois pour une zone Route 53, plus le
  développement et la maintenance d'une mise à jour DNS au démarrage.
- Conséquences : l'adresse reste réservée tant que l'Elastic IP existe ; la libérer
  (`enable_elastic_ip = false` ou `terraform destroy`) quand la démonstration n'est plus
  utilisée. Pendant le premier démarrage, l'adresse change au moment de l'association :
  cloud-init réessaie ses téléchargements.
