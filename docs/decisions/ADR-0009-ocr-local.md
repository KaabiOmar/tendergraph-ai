# ADR-0009 — OCR local plutôt qu'Amazon Textract

- Statut : accepté
- Contexte : Amazon Textract n'est accessible qu'aux comptes Paid Plan.
- Décision : OCRmyPDF (Tesseract, langue `fra`) dans l'image du worker, derrière
  l'interface `DocumentParser`. Textract pourra être ajouté comme implémentation
  alternative si le compte passe en Paid Plan.
- Conséquences : coût nul, qualité moindre sur les tableaux scannés ; documents
  peu lisibles signalés dans `ParsedDocument.issues`.
