# Module `lambda` — non retenu pour l'instant (ADR-0020)

Les collecteurs écrivent dans un Data Lake local (`file://`) et publient sur Kafka :
les faire tourner en Lambda demanderait d'abord un stockage S3 natif et une
publication sans Kafka. Au prototype, la collecte tourne sur l'instance de
démonstration (`scripts/refresh.py`). Ce module reste vide tant que ce chantier
n'est pas décidé.
