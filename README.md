# Smart Contract Dev Pipeline 2.0

Pipeline robuste pour le développement, le test, l'analyse statique et la vérification formelle de Smart Contracts.

[![CI Status](https://github.com/org/smart-contract-pipeline/actions/workflows/pipeline.yml/badge.svg)](https://github.com/org/smart-contract-pipeline/actions/workflows/pipeline.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Foundry](https://img.shields.io/badge/Foundry-latest-orange)](https://book.getfoundry.sh/)

---

## 📖 Table des matières

- [Fonctionnalités](#-fonctionnalités)
- [Architecture](#-architecture)
- [Prérequis](#-prérequis)
- [Installation](#-installation)
- [Configuration](#-configuration)
- [Utilisation](#-utilisation)
  - [Démarrage rapide](#démarrage-rapide)
  - [Pipeline complet](#pipeline-complet)
  - [CLI](#cli)
  - [API REST](#api-rest)
- [Développement](#-développement)
- [Tests](#-tests)
- [Analyse de sécurité](#-analyse-de-sécurité)
- [CI/CD](#-cicd)
- [Structure du projet](#-structure-du-projet)
- [Dépannage](#-dépannage)
- [Licence](#-licence)

---

## ✨ Fonctionnalités

| Domaine | Outil | Description |
|---------|-------|-------------|
| **Compilation** | Foundry (Forge) | Compilation Solidity haute performance |
| **Tests** | Foundry | Tests unitaires, fuzzing et tests différentiels |
| **Analyse Statique** | Slither | Détection de vulnérabilités et anti-patterns |
| **Vérification Formelle** | Halmos | Exécution symbolique et preuve d'invariants |
| **Blockchain Locale** | Anvil | Nœud Ethereum local pour les tests d'intégration |
| **LLM Local** | Ollama | Génération de code via DeepSeek-Coder |
| **Base Vectorielle** | ChromaDB | RAG sur la documentation Web3 |
| **Cache & Bus** | Redis | File d'attente et communication inter-agents |
| **Base de Données** | PostgreSQL | Persistance des tâches et résultats |
| **Dashboard** | Next.js + FastAPI | Interface web de monitoring |

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                      WEB DASHBOARD (Next.js)                    │
│                         Port 3000                               │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                     API FASTAPI (Pipeline)                      │
│                         Port 8000                               │
│  ┌───────────┬─────────────┬──────────────┬──────────────────┐  │
│  │  Agents   │  Pipeline   │  Security    │  Communication   │  │
│  │  (LLM)    │  (DAG)      │  (Shield)    │  (MessageBus)    │  │
│  └───────────┴─────────────┴──────────────┴──────────────────┘  │
└──┬──────────┬──────────┬──────────┬──────────┬──────────┬───────┘
   │          │          │          │          │          │
   ▼          ▼          ▼          ▼          ▼          ▼
┌──────┐  ┌──────┐  ┌──────┐  ┌──────┐  ┌──────┐  ┌──────────┐
│ PG   │  │Redis │  │Chroma│  │Anvil │  │Ollama│  │ Foundry  │
│ 5432 │  │ 6379 │  │ 8000 │  │ 8545 │  │11434 │  │  (CLI)   │
└──────┘  └──────┘  └──────┘  └──────┘  └──────┘  └──────────┘
```

---

## 📋 Prérequis

- **Docker** ≥ 24.0 et **Docker Compose** ≥ 2.20
- **Python** ≥ 3.11
- **Foundry** (`foundryup`) — [Installation](https://book.getfoundry.sh/getting-started/installation)
- **Node.js** ≥ 20 (pour le dashboard, optionnel)
- **GPU NVIDIA** avec drivers ≥ 535 (optionnel, pour accélération Ollama)

Vérification des prérequis :

```bash
docker --version
docker compose version
python --version
forge --version
node --version
```

---

## 🚀 Installation

### 1. Cloner le dépôt

```bash
git clone https://github.com/org/smart-contract-pipeline.git
cd smart-contract-pipeline
```

### 2. Installer les dépendances Python

```bash
python -m venv .venv

# Linux / macOS
source .venv/bin/activate

# Windows (PowerShell)
.venv\Scripts\Activate.ps1

pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Installer Foundry et les bibliothèques Solidity

```bash
# Installer Foundry (si absent)
curl -L https://foundry.paradigm.xyz | bash
foundryup

# Installer les bibliothèques
forge install foundry-rs/forge-std --no-commit
forge install OpenZeppelin/openzeppelin-contracts --no-commit
```

### 4. Installer le dashboard (optionnel)

```bash
npm install
```

Le dashboard Next.js vit a la racine (`app/`, `components/`, `lib/`). Il
attaque l'API FastAPI sur `http://localhost:8000` (surchargeable via
`NEXT_PUBLIC_API_URL`). Lancement :

```bash
npm run dev        # http://localhost:3000
```

Pages disponibles :

- `/` — vue d'ensemble (workflows recents, lancement, audit demo)
- `/tasks/{taskId}` — revue HITL avec **diff side-by-side** (code de
  reference vs code genere) et boutons Approuver / Rejeter.

Endpoints utilises : `/api/workflows/`, `/api/security/audit`,
`/api/artifacts/`, `/api/diffs/{taskId}`.

### 5. Démarrer l'infrastructure Docker

```bash
# Copier le fichier d'environnement
cp .env.example .env

# Démarrer tous les services
docker compose up -d

# Vérifier l'état
docker compose ps
```

### 6. Télécharger les modèles Ollama

```bash
docker exec -it pipeline_ollama ollama pull deepseek-coder:6.7b-instruct
docker exec -it pipeline_ollama ollama pull nomic-embed-text
```

---

## ⚙️ Configuration

### Fichiers de configuration

| Fichier | Rôle |
|---------|------|
| `settings.json` | Configuration globale (DB, Redis, LLM, logging) |
| `project_config.yaml` | Configuration du projet de smart contract (DAG, quality gates) |
| `slither.config.json` | Configuration de Slither |
| `docker-compose.yml` | Orchestration des services |
| `.env` | Variables d'environnement sensibles |

### Variables d'environnement (`.env`)

```bash
# Base de données
DATABASE_URL=postgresql+asyncpg://pipeline:pipeline@localhost:5432/pipeline

# Redis
REDIS_URL=redis://localhost:6379/0

# ChromaDB
CHROMA_HOST=localhost
CHROMA_PORT=8000

# Ollama
OLLAMA_URL=http://localhost:11434

# Blockchain
ETH_RPC_URL=http://localhost:8545

# API Keys (optionnel)
INFURA_API_KEY=votre_cle_infura
```

### Configuration GPU

Le pipeline supporte **l'accélération GPU automatique** pour Ollama.

#### Détection automatique (recommandé)

Par défaut, `settings.json` utilise `"num_gpu": -1` et `docker-compose.yml` utilise `gpus: all`. Cela signifie :

- **Avec GPU NVIDIA** → Ollama détecte et utilise automatiquement tous les GPU disponibles
- **Sans GPU** → Ollama bascule automatiquement en mode CPU (aucune erreur)

#### Prérequis pour GPU

1. **Drivers NVIDIA** ≥ 535
2. **NVIDIA Container Toolkit** installé :

```bash
# Ubuntu/Debian
distribution=$(. /etc/os-release; echo $ID$VERSION_ID)
curl -s -L https://nvidia.github.io/libnvidia-container/gpgkey | sudo apt-key add -
curl -s -L https://nvidia.github.io/libnvidia-container/$distribution/libnvidia-container.list | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit
sudo systemctl restart docker
```

3. Vérification :

```bash
docker run --rm --gpus all nvidia/cuda:12.0-base nvidia-smi
```

#### Contrôle manuel

Pour forcer un mode spécifique, modifier `.env` :

```bash
# Utiliser uniquement les 2 premiers GPU
OLLAMA_NUM_GPU=2
OLLAMA_GPUS=device=0,1

# CPU uniquement (pas de GPU)
OLLAMA_NUM_GPU=0
OLLAMA_GPUS=0

# Auto-détection (défaut)
OLLAMA_NUM_GPU=-1
OLLAMA_GPUS=all
```

Puis redémarrer :

```bash
docker compose up -d ollama
```

#### Vérification de l'utilisation GPU

```bash
# Vérifier que le GPU est bien détecté
docker exec -it pipeline_ollama nvidia-smi

# Vérifier la config active
docker exec -it pipeline_ollama ollama ps
# → La colonne PROCESSOR doit afficher "GPU" si actif
```

Et décommenter le bloc `deploy` du service `ollama` dans `docker-compose.yml`.

---

## 🎮 Utilisation

### Démarrage rapide

```bash
# 1. Démarrer l'infrastructure
docker compose up -d postgres redis chromadb anvil ollama

# 2. Lancer l'API
docker compose up -d api
# ou en local :
uvicorn src.api.web_dashboard:app --reload --port 8000

# 3. Vérifier la santé
curl http://localhost:8000/health
```

### Pipeline complet

```bash
# Compiler les contrats
forge build

# Lancer les tests
forge test -vvv

# Analyse statique
python scripts/run_slither.py

# Vérification formelle
python scripts/run_halmos.py

# Exécuter le pipeline complet via l'API
curl -X POST http://localhost:8000/api/workflows/execute \
  -H "Content-Type: application/json" \
  -d '{"project_id": "proj_123"}'
```

### CLI

Le projet expose une CLI via `click` :

```bash
# Afficher l'aide
python -m src.cli --help

# Lancer un sprint
python -m src.cli sprint run --config project_config.yaml

# Vérifier le statut
python -m src.cli sprint status

# Afficher les métriques
python -m src.cli metrics

# Gérer les profils
python -m src.cli profile list
python -m src.cli profile create --name dev
python -m src.cli profile delete --name dev
```

### API REST

| Endpoint | Méthode | Description |
|----------|---------|-------------|
| `/api/health` | GET | Vérification de santé |
| `/api/status` | GET | Statut global |
| `/api/metrics` | GET | Métriques |
| `/api/projects/` | GET/POST | Projets |
| `/api/projects/{id}` | GET/PUT/PATCH/DELETE | Détail / mise à jour |
| `/api/tasks/` | GET/POST | Tâches |
| `/api/tasks/{id}` | GET/PUT/DELETE | Détail d'une tâche |
| `/api/tasks/{id}/human-validate` | POST | Validation humaine (HITL) |
| `/api/tasks/{id}/retry` | POST | Relancer une tâche |
| `/api/tasks/{id}/cancel` | POST | Annuler une tâche |
| `/api/workflows/execute` | POST | Exécuter le DAG d'un projet |
| `/api/workflows/plan` | POST | Planifier (ArchitectAgent) |
| `/api/workflows/` | GET | Exécutions récentes |
| `/api/workflows/{id}` | GET | Statut d'une exécution |
| `/api/security/audit` | POST | Audit de sécurité (Slither/Halmos/Forge réels) |
| `/api/security/reports` | GET | Derniers audits |
| `/api/artifacts/` | GET | Liste des artefacts |
| `/api/artifacts/{id}` | GET | Détail d'un artefact |
| `/api/diffs/{task_id}` | GET | Diff side-by-side (revue HITL) |
| `/api/diffs/{task_id}/unified` | GET | Diff unifié |
| `/ws` | WebSocket | Événements temps réel |
| `/api/docs` | GET | Documentation Swagger |
| `/api/openapi.json` | GET | Schéma OpenAPI |

Exemple :

```bash
# Exécuter le pipeline d'un projet
curl -X POST http://localhost:8000/api/workflows/execute \
  -H "Content-Type: application/json" \
  -d '{"project_id": "proj_123"}'

# Auditer un code Solidity
curl -X POST http://localhost:8000/api/security/audit \
  -H "Content-Type: application/json" \
  -d '{"code": "pragma solidity ^0.8.24; contract T {}", "contract_name": "T", "level": "level_1"}'

# Consulter le diff d'une tâche (revue HITL)
curl http://localhost:8000/api/diffs/task_001
```

---

## 🛠️ Développement

### Structure du dépôt

```
.
├── contracts/              # Contrats Solidity
├── test/                   # Tests Foundry
├── script/                 # Scripts de déploiement
├── lib/                    # Dépendances Solidity (forge-std, OZ)
├── src/                    # Code Python du pipeline
│   ├── agents/             # Agents LLM (architect, developer, ...)
│   ├── api/                # FastAPI
│   ├── communication/      # MessageBus, models
│   ├── core/               # Modèles, exceptions
│   ├── pipeline/           # Orchestration DAG
│   ├── security/           # ShieldOrchestrator
│   └── utils/              # Logger structuré, helpers
├── scripts/                # Scripts CI (slither, halmos)
├── workspace/              # Sortie des builds
├── docker-compose.yml
├── settings.json
├── project_config.yaml
└── README.md
```

### Formatage du code

```bash
# Python
black src/ test/ scripts/
ruff check src/ test/ scripts/

# Solidity
forge fmt
```

### Pré-commit hooks

```bash
pip install pre-commit
pre-commit install
```

---

## 🧪 Tests

### Tests Solidity

```bash
# Tous les tests
forge test

# Verbosité maximale
forge test -vvvv

# Test spécifique
forge test --match-test testIncrement

# Avec couverture
forge coverage

# Fuzzing
forge test --fuzz-runs 10000
```

### Tests Python

```bash
# Tous les tests (pytest ne collecte que les fichiers test_*.py de test/)
pytest

# Avec couverture
pytest --cov=src --cov-report=html

# Tests spécifiques
pytest test/test_shield_orchestrator.py -v
```

### Test d'intégration des imports

```bash
python test_imports.py
```

---

## 🔒 Analyse de sécurité

### Slither

```bash
# Via le script wrapper
python scripts/run_slither.py

# Direct
slither . --config-file slither.config.json

# Rapport JSON
slither . --json slither-report.json
```

### Halmos

```bash
# Via le script wrapper
python scripts/run_halmos.py

# Direct
halmos --contract VaultTest --function testInvariant
```

### Rapport de sécurité

Les rapports sont générés dans `./security_reports/` :

```
security_reports/
├── test_task_001_security_report.json
└── test_task_001_security_report.md
```

---

## 🔄 CI/CD

Le workflow GitHub Actions (`.github/workflows/pipeline.yml`) exécute :

1. **Installation** : Python 3.11 + Foundry
2. **Build** : `forge build`
3. **Tests** : `forge test -vv`
4. **Analyse statique** : `python scripts/run_slither.py`
5. **Vérification formelle** : `python scripts/run_halmos.py`

### Déclencheurs

- Push sur `main` / `master`
- Pull request vers `main` / `master`

---

## 📁 Structure du projet

### Services Docker

| Service | Image | Port | Rôle |
|---------|-------|------|------|
| `postgres` | postgres:15-alpine | 5432 | Base de données |
| `redis` | redis:7-alpine | 6379 | Cache & bus |
| `chromadb` | chromadb/chroma:0.4.22 | 8001 | Base vectorielle |
| `anvil` | foundry:latest | 8545 | Blockchain locale |
| `ollama` | ollama/ollama:latest | 11434 | LLM local |
| `api` | build local | 8000 | FastAPI |

### Volumes persistants

- `postgres_data` : données PostgreSQL
- `redis_data` : données Redis
- `chroma_data` : embeddings ChromaDB
- `ollama_data` : modèles LLM téléchargés

---

## 🔧 Dépannage

### Le conteneur `api` ne démarre pas

```bash
# Vérifier les logs
docker compose logs api

# Vérifier que `src/` existe
ls -la src/

# Reconstruire
docker compose build --no-cache api
docker compose up -d api
```

### Erreur `forge-std` corrompu

```bash
# Réinstaller proprement
rm -rf lib/forge-std
forge install foundry-rs/forge-std --no-commit

# Nettoyer le cache
rm -rf cache_forge/ out/
forge build
```

### Conflit de port

```bash
# Identifier le processus
lsof -i :8000    # Linux/macOS
netstat -ano | findstr :8000    # Windows

# Ou modifier les ports dans docker-compose.yml
```

### Problème de cache avec chemins Windows

```bash
# Supprimer le cache (régénéré automatiquement)
rm -rf cache_forge/ out/

# Vérifier .gitignore
cat .gitignore | grep cache_forge
```

### Ollama n'utilise pas le GPU

```bash
# Vérifier la détection GPU
docker exec -it pipeline_ollama nvidia-smi

# Vérifier la config
docker exec -it pipeline_ollama ollama ps

# Activer dans settings.json
# "num_gpu": 1
```

### Erreur de connexion à la base

```bash
# Vérifier que postgres est sain
docker compose ps postgres
docker compose exec postgres pg_isready -U pipeline
```

---

## 📚 Ressources

- [Foundry Book](https://book.getfoundry.sh/)
- [Slither Documentation](https://github.com/crytic/slither)
- [Halmos Documentation](https://github.com/a16z/halmos)
- [Ollama Documentation](https://github.com/ollama/ollama)
- [FastAPI Documentation](https://fastapi.tiangolo.com/)
- [OpenZeppelin Contracts](https://docs.openzeppelin.com/contracts/)

---

## 🤝 Contribution

1. Fork le projet
2. Créer une branche (`git checkout -b feature/ma-feature`)
3. Commit (`git commit -m 'feat: ajout de ma feature'`)
4. Push (`git push origin feature/ma-feature`)
5. Ouvrir une Pull Request

Voir [CONTRIBUTING.md](CONTRIBUTING.md) pour plus de détails.

---

## 📄 Licence

Ce projet est distribué sous licence **MIT**. Voir [LICENSE](LICENSE) pour plus d'informations.

---

## 👥 Auteurs

- **DevSquad** — Développement initial
- Voir la liste complète des contributeurs sur [GitHub](https://github.com/org/smart-contract-pipeline/graphs/contributors)

---

**Version** : 2.0.0
**Dernière mise à jour** : 2026-09-10