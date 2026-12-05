# Évaluation du RAG

2026-12-05 · embeddings `embed-v4.0` · reranker `rerank-v3.5` · génération `command-a-03-2025` · top 5 · 39 questions avec réponse, 6 hors base

## Recherche (questions avec réponse)

| Mode | hit@5 | recall@5 | MRR | latence médiane |
|---|---|---|---|---|
| vector | 95 % | 95 % | 0.93 | 3 ms |
| keyword | 85 % | 85 % | 0.79 | 2 ms |
| hybrid | 95 % | 95 % | 0.88 | 5 ms |
| hybrid_rerank | 100 % | 100 % | 0.93 | 5209 ms |

## Réponses

| Mode | réponses correctes | citations justes | refus corrects (hors base) | refus à tort | latence médiane totale |
|---|---|---|---|---|---|
| vector | 92 % | 93 % | 100 % | 3 % | 3005 ms |
| hybrid | 92 % | 97 % | 100 % | 3 % | 3010 ms |
| hybrid_rerank | 97 % | 97 % | 100 % | 0 % | 5968 ms |

## Par type de question (réponses correctes)

| Mode | fact | paraphrase | multi | trap |
|---|---|---|---|---|
| vector | 100 % | 90 % | 60 % | 100 % |
| hybrid | 100 % | 80 % | 80 % | 100 % |
| hybrid_rerank | 100 % | 100 % | 80 % | 100 % |

## Échecs

- `vector` `p04` : manque : justificatif. Réponse : "Si le client résilie son contrat fibre pendant la période d'engagement de 12 mois, il doit payer les mensualités restantes jusqu'à la fin de l'engagement [1]. Les frais de résiliation ne sont pas mentionnés dans les sour"
- `vector` `m02` : manque : rendre | renvoy | restitu. Réponse : "Le client peut résilier sans frais [1,4] sur présentation d'un justificatif de domicile [1]. Il doit emporter sa box [2], qui n'est pas échangée lors du déménagement [2]."
- `vector` `m03` : refus à tort. Réponse : 'Je ne trouve pas cette information dans la base de connaissances. Ne répondez pas de mémoire : proposez un rappel au client ou transférez à un superviseur.'
- `hybrid` `p04` : manque : justificatif. Réponse : "Si le client résilie son contrat fibre pendant la période d'engagement de 12 mois, il devra payer les mensualités restantes jusqu'à la fin de l'engagement [4]. Les frais de résiliation ne sont pas mentionnés dans les sou"
- `hybrid` `p10` : refus à tort. Réponse : 'Je ne trouve pas cette information dans la base de connaissances. Ne répondez pas de mémoire : proposez un rappel au client ou transférez à un superviseur.'
- `hybrid` `m02` : manque : rendre | renvoy | restitu. Réponse : 'Le client ne paie pas de frais de résiliation [1, 2]. Il doit emporter sa box [3].'
- `hybrid_rerank` `m02` : manque : rendre | renvoy | restitu. Réponse : "Le client peut résilier sans frais [1, 3] sur présentation d'un justificatif de domicile [1]. Il emporte sa box [2], qui n'est pas échangée lors du déménagement [2]."
