# Assistant RAG pour téléconseillers

Pendant un appel, le téléconseiller tape la question du client et l'assistant répond **à partir de la base de connaissances interne**, avec **les sources citées**. Si l'information n'y est pas, il le dit et **conseille l'escalade** au lieu d'inventer un prix ou un délai.

Démonstration sur **Lumio Télécom**, un opérateur télécom **fictif** : 25 articles internes (offres, facturation, pannes, résiliation, portabilité, procédures d'appel) rédigés pour ce projet.

![Console du conseiller](docs/console.png)

## Résultats

Évaluation sur **45 questions de référence** ([evals/dataset.json](evals/dataset.json)) : 39 ont leur réponse dans la base (faits précis, paraphrases avec les mots du client, questions qui croisent deux articles, pièges), 6 n'y sont pas. Rapport complet : [evals/results/command-a-03-2025.md](evals/results/command-a-03-2025.md).

**Recherche** : l'article attendu est-il dans les 5 extraits envoyés au LLM ?

| Mode | hit@5 | recall@5 | MRR |
|---|---|---|---|
| Vecteurs seuls | 95 % | 95 % | 0,93 |
| Plein texte seul | 85 % | 85 % | 0,79 |
| Hybride (RRF) | 95 % | 95 % | 0,88 |
| **Hybride + reranking** | **100 %** | **100 %** | **0,93** |

**Réponses** : les faits attendus (prix, délais, montants) sont-ils dans la réponse, et les sources citées sont-elles les bonnes ?

| Mode | Réponses correctes | Citations justes | Refus corrects (hors base) | Refus à tort |
|---|---|---|---|---|
| Vecteurs seuls | 92 % | 93 % | 6/6 | 3 % |
| Hybride (RRF) | 92 % | 97 % | 6/6 | 3 % |
| **Hybride + reranking** | **97 %** | **97 %** | **6/6** | **0 %** |

**Temps de réponse réel** (API Cohere, mode par défaut) : **1,0 à 1,4 s** par question, dont 0,5 à 0,7 s de recherche et de reranking. Une question hors base répond en **0,6 s**, puisque le LLM n'est pas appelé. Les latences du rapport d'évaluation sont plus élevées parce qu'elles incluent les pauses imposées par les limites de débit de la clé d'essai.

**Ce que montrent les chiffres**
- Sur ce corpus, la fusion RRF seule n'améliore pas la recherche vectorielle : le plein texte ramène parfois des extraits moins utiles. C'est le **reranking** qui fait la différence (100 % de hit@5) et qui permet de détecter les questions hors base sans appeler le LLM.
- Le seul échec du mode par défaut (`m02`, déménagement à l'étranger) est une erreur de raisonnement : la réponse mélange deux articles et dit que le client « emporte sa box », ce qui vaut pour un transfert de ligne, alors qu'après une résiliation il doit la rendre.
- D'une exécution à l'autre, les scores varient d'environ 3 points (une question sur 39). Les écarts entre modes inférieurs à cela ne sont pas significatifs.

![Supervision](docs/supervision.png)

## Fonctionnalités

**Côté conseiller**
- Question en langage naturel, y compris avec les mots du client (« il a plus internet depuis ce matin »).
- Réponse courte et directement utilisable en ligne. Chaque information est suivie de sa source `[n]`, et un clic sur la citation affiche l'extrait.
- Si la question sort de la base : alerte **« Escalade conseillée »** et aucune réponse inventée.

**Côté superviseur**
- Gestion de la base : ajout de documents (Markdown, texte, PDF), remplacement d'une version, suppression.
- **Questions sans réponse** : la liste de ce qui manque à la base, donc des sujets à documenter.
- Documents les plus cités, temps de réponse, création des comptes conseillers.

**Technique**
- Recherche **hybride** : vecteurs (pgvector, index HNSW) et plein texte PostgreSQL en français, fusionnés par *Reciprocal Rank Fusion*, puis **reranking** par un cross-encoder.
- Un **seuil de pertinence** après reranking : si aucun extrait n'est pertinent, la réponse « hors base » est donnée sans appeler le LLM.
- **Une seule base PostgreSQL** pour les utilisateurs, documents, extraits, vecteurs et l'index plein texte.
- Authentification JWT (session de 8 h), deux rôles, comptes créés par un superviseur.
- Fournisseur LLM derrière une interface : Cohere par défaut, et un **faux LLM déterministe** qui fait tourner tous les tests et une démo sans clé d'API.

## Architecture

```mermaid
flowchart LR
    C([Conseiller]) --> W[Interface React]
    S([Superviseur]) --> W
    W -- /api --> A[API FastAPI]
    A --> R{Recherche}
    R -- "vecteurs (HNSW)" --> P[(PostgreSQL<br/>pgvector + plein texte FR)]
    R -- "plein texte" --> P
    R --> F[Fusion RRF] --> K[Reranking<br/>rerank-v3.5] --> T{Score ≥ seuil ?}
    T -- non --> N[« Escalade conseillée »<br/>sans appel LLM]
    T -- oui --> G[Génération sourcée<br/>Command A] --> A
    A -- questions + réponses --> P
```

| Étape | Choix | Pourquoi |
|---|---|---|
| Découpage | Par section Markdown, avec titre et intertitre dans chaque extrait | « 48 heures ouvrées » reste rattaché à « Intervention d'un technicien » |
| Embeddings | `embed-v4.0` (1 024 dimensions), type requête ou document | Multilingue ; les questions et les documents sont encodés différemment |
| Recherche | Vecteurs + plein texte français, fusion RRF | Les deux se complètent : sens et mots exacts (numéros, noms d'offres) |
| Reranking | `rerank-v3.5`, seuil 0,1 | Réordonne les candidats et détecte qu'aucun n'est pertinent |
| Génération | `command-a-03-2025`, température 0,1 | Consignes strictes : citer, ne rien inventer, formule d'escalade fixe |

## Démarrage

Prérequis : Docker. Une clé [Cohere](https://dashboard.cohere.com/) (la clé d'essai gratuite suffit), ou `LLM_PROVIDER=fake` pour une démo hors ligne.

```bash
cp .env.example .env          # renseigner COHERE_API_KEY
docker compose up -d --build
```

Ouvrir http://localhost:3000 et se connecter en superviseur : `superviseur@lumio.example` / `superviseur` (à changer dans `.env`). La base de connaissances de démonstration ([kb/](kb/)) est indexée au premier démarrage. Documentation de l'API : http://localhost:8000/docs.

## Tests

```bash
cd backend
uv sync
uv run pytest                  # 22 tests ; ceux de l'API utilisent PostgreSQL (docker compose up -d db)
uv run ruff check . ../evals
```

Les tests de l'API tournent sur une vraie base PostgreSQL avec pgvector et le faux LLM : rôles, envoi et remplacement de documents, réponses sourcées, refus hors base, statistiques. La CI lance aussi la compilation TypeScript du frontend et la construction des images Docker.

## Structure

```text
├── kb/                    # base de connaissances fictive (25 articles)
├── backend/app/
│   ├── rag/
│   │   ├── chunking.py    # découpage par section (Markdown, texte, PDF)
│   │   ├── ingest.py      # extraction, découpage, embeddings, stockage (versionné par empreinte)
│   │   ├── retrieval.py   # vecteurs, plein texte, fusion RRF, reranking + seuil
│   │   ├── generation.py  # prompt sourcé, lecture des citations, détection du refus
│   │   └── pipeline.py    # question -> réponse, chronométrée par étape
│   ├── llm.py             # Cohere + faux LLM hors ligne
│   ├── routes/            # auth, documents, assistant, statistiques
│   └── db.py              # schéma PostgreSQL (pgvector + tsvector)
├── frontend/              # React + TypeScript (Vite), servi par nginx
├── evals/                 # 45 questions de référence et script d'évaluation
└── docker-compose.yml     # db + api + web
```

## Limites

- **La base de connaissances est fictive et petite** (25 articles). Sur des milliers de documents, il faudrait des filtres par thème et réévaluer le seuil de reranking.
- **Le jeu d'évaluation a été écrit par l'auteur de la base**, donc ses formulations sont plus proches des articles que celles de vrais conseillers. Des questions réelles, tirées de la table `questions`, seraient la prochaine étape.
- **La vérification automatique des réponses cherche les faits attendus** (chiffres, mots-clés) : elle ne juge pas la clarté ni l'absence d'informations en trop.
- **Pas de mémoire de conversation** : chaque question est traitée seule.
- **Clé d'essai Cohere** : ses limites de débit (10 reranks, 20 générations par minute) allongent fortement les réponses quand plusieurs conseillers posent des questions en même temps.
