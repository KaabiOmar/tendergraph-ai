# ADR-0008 — Client LLM indépendant du fournisseur

- Statut : accepté
- Décision : `ai.interfaces.LLMClient` avec deux implémentations prévues :
  modèle local (serveur compatible OpenAI, type Ollama) pour le développement et
  les tests, Amazon Bedrock pour la démonstration et l'évaluation finale.
  Sorties structurées validées par Pydantic ; prompts versionnés ; tokens journalisés.
- Contexte budgétaire : Bedrock est accessible sur un compte Free Plan mais
  consomme les crédits ; plafond de tokens par job obligatoire.
- À vérifier à l'implémentation : modèles disponibles en `eu-west-3` ou via
  inférence inter-régions, et tarifs.
