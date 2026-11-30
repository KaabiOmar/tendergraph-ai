# Module `scheduler`

Deux planifications EventBridge Scheduler (fuseau Europe/Paris) appellent
directement `ec2:StartInstances` / `ec2:StopInstances` sur la seule instance de
démonstration : allumée de 8 h à 19 h les jours ouvrés (≈ 230 h/mois au lieu de
730). Pas de Lambda. Les premières 14 millions d'invocations par mois sont gratuites
d'après le fichier de prix public (`pricing/eu-west-3.json`).
