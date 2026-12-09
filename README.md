# Simulador de Overcommit de Memória + OOM Killer

Trabalho Final de Sistemas Operacionais, IFCE Maracanaú. 

Equipe: Livia Leite, Natanael Nogueira e Renan de França

Slides: https://docs.google.com/presentation/d/1zW8qgw98qXlSSu0_Yhx9JY66Lpu89l2sM1TGgUTmF8Q/edit?usp=sharing

## O que o simulador mostra

Um programa que faz `malloc()` só **reserva endereços virtuais**. A RAM física
só é consumida quando as páginas são tocadas (paginação sob demanda). Como
quase nenhum programa usa tudo o que reserva, o Linux permite que a soma das
reservas ultrapasse a RAM (**overcommit**). Quando a aposta falha e a RAM
acaba, o kernel escolhe um processo para matar (**OOM Killer**).

O simulador compara duas decisões de projeto:

| Decisão | Opções simuladas |
|---|---|
| Quem pode reservar memória? | `estrito` (Linux modo 2), `heuristico` (modo 0, padrão), `liberado` (modo 1) |
| Quem morre quando a RAM acaba? | `maior_uso`, `mais_recente`, `aleatorio`, `oom_score` (inspirada no Linux) |

Tópicos da disciplina envolvidos: **memória virtual** (reserva x uso real,
paginação sob demanda), **gerenciamento de processos** (estados, escolha da
vítima) e **impasses** (esgotamento de recurso e recuperação matando processos).

## Como executar

Requisitos: Python 3.8+ (sem bibliotecas externas). 
```bash
python3 simulador.py cenario/reserva_inflada.json
python3 simulador.py cenario/aposta_falha.json --detalhar oom_score            # log tick a tick
python3 simulador.py cenario/aposta_falha.json --semente 7                     # muda o sorteio
python3 simulador.py cenario/sobrecarga_progressiva.json --detalhar oom_score
python3 simulador.py cenario/pico_concorrencia.json --detalhar mais_recente
python3 simulador.py cenario/prioridades_oom.json --detalhar oom_score
```

Gráfico opcional (precisa de `pip install matplotlib`):

```bash
python3 grafico.py cenario/aposta_falha.json oom_score
```

## Formato de entrada (JSON)

```json
{
  "descricao": "texto livre",
  "ram_mb": 2048,
  "processos": [
    {
      "nome": "postgres",
      "chegada": 0,
      "reservado_mb": 1200,
      "uso_final_mb": 800,
      "crescimento_mb": 200,
      "duracao": 20,
      "oom_score_adj": -900
    }
  ]
}
```

| Campo | Significado |
|---|---|
| `chegada` | tick em que o processo pede memória |
| `reservado_mb` | memória virtual reservada (o `malloc`) |
| `uso_final_mb` | RAM que ele realmente vai tocar (nunca maior que a reserva) |
| `crescimento_mb` | MB tocados por tick (simula os page faults) |
| `duracao` | ticks de execução até terminar sozinho |
| `oom_score_adj` | de -1000 (imune) a +1000 (sacrificável); opcional, padrão 0 |

## Exemplos de saída

Veja a pasta `outputs/`:

- `saida_reserva_inflada.txt`: cenário em que o overcommit compensa
- `saida_aposta_falha.txt`: cenário em que o overcommit falha e a política de vítima importa
- `grafico_oom_score.png`: memória reservada x demandada x RAM ao longo do tempo

Trecho (cenário `aposta_falha`):

```
Configuração                         Aceit Recus Concl Mortos  Travou  Reserv%  Perdido Crít.perd
Estrito (sem overcommit)                 3     3     3      0     não       88        0         0
Liberado, SEM OOM Killer                 6     0     0      0     SIM      234       19         1
Heurístico + OOM: maior uso              6     0     4      2     não      234       13         1
Heurístico + OOM: oom_score              6     0     5      1     não      234        4         0
```

## Limitações do modelo (simplificações assumidas)

- Não há swap: a capacidade é só a RAM.
- O tempo é discreto (ticks) e o crescimento de memória é linear.
- O `oom_score` é uma versão simplificada da fórmula `oom_badness` do Linux.
- A política `aleatorio` depende da semente; o resultado muda entre execuções com sementes diferentes.

## Declaração de uso de IA

Uso do claude para produção do código e gráficos. 
