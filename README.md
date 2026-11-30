# EdgeBet SuperAgent

Protótipo de análise quantitativa de futebol. O projeto reúne scripts que geram uma API Python com FastAPI e um painel em português com Next.js. A modelagem usa Dixon–Coles para estimar probabilidades a partir de resultados esportivos.

## Organização

| Arquivo ou pasta | Papel |
| --- | --- |
| `build_project.py` | Geração da estrutura inicial e das dependências da API. |
| `build_backend.py` | Geração da API e da lógica de análise. |
| `build_frontend.py` | Geração do painel. |
| `build_delivery.py` | Geração de arquivos de empacotamento e instruções locais. |
| `frontend-resolution/` | Manifesto e lockfile usados na resolução de dependências do painel. |

Os geradores usam caminhos locais da máquina em que o protótipo foi montado. Antes de reproduzir a execução em outro ambiente, revise e adapte esses caminhos para uma pasta de trabalho isolada.
