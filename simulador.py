#!/usr/bin/env python3
"""
Simulador de Overcommit de Memória + OOM Killer
===============================================
Trabalho Final de Sistemas Operacionais - IFCE Maracanaú

IDEIA CENTRAL
    Quando um programa faz malloc()/mmap(), ele RESERVA espaço de endereços
    virtuais. Mas a RAM só é consumida de verdade quando o programa TOCA nas
    páginas (page fault -> paginação sob demanda). Como quase ninguém usa tudo
    o que reserva, o Linux permite reservar mais do que a RAM existente
    (OVERCOMMIT). A aposta é: "todos juntos não vão usar tudo".
    Quando a aposta falha, a RAM acaba e o kernel precisa escolher um
    processo para matar: o OOM KILLER.

O QUE O SIMULADOR COMPARA
    Parte 1 - POLÍTICA DE OVERCOMMIT (quem pode reservar memória?)
        estrito    -> equivale ao vm.overcommit_memory = 2 do Linux
        heuristico -> equivale ao vm.overcommit_memory = 0 (padrão do Linux)
        liberado   -> equivale ao vm.overcommit_memory = 1
    Parte 2 - POLÍTICA DE VÍTIMA (quem morre quando a RAM acaba?)
        maior_uso, mais_recente, aleatorio, oom_score (inspirada no Linux)

COMO O TEMPO FUNCIONA
    A simulação anda em "ticks" (1 tick = 1 passo de tempo). Em cada tick:
        1. chegam processos novos e pedem memória (overcommit decide)
        2. cada processo em execução toca em mais páginas (usa mais RAM)
        3. se a RAM estourou: OOM Killer age (ou o sistema trava)
        4. processos que terminaram devolvem a memória

Uso:
    python3 simulador.py cenarios/reserva_inflada.json
    python3 simulador.py cenarios/aposta_falha.json --detalhar oom_score
"""

import argparse
import json
import random
from dataclasses import dataclass


# =============================================================================
# 1. MODELO DE DADOS
# =============================================================================

@dataclass
class Processo:
    """Um processo, com o que ele PEDE e o que ele realmente USA."""

    # --- dados de entrada (vêm do arquivo JSON) ---
    pid: int
    nome: str
    chegada: int          # tick em que o processo pede memória
    reservado_mb: int     # memória virtual reservada (o "malloc")
    uso_final_mb: int     # quanto de RAM ele vai realmente tocar (<= reservado)
    crescimento_mb: int   # quantos MB ele toca por tick (demand paging)
    duracao: int          # quantos ticks ele roda antes de terminar sozinho
    oom_score_adj: int = 0  # ajuste do admin: -1000 (imune) até +1000 (sacrificável)

    # --- estado que muda durante a simulação ---
    estado: str = "futuro"  # futuro | rodando | concluido | recusado | morto | travado
    uso_mb: int = 0          # RAM física realmente em uso agora (o "RSS")
    inicio: int = -1         # tick em que foi aceito
    ticks_executados: int = 0

    def __post_init__(self):
        # Não dá para usar mais do que reservou (senão seria segmentation fault)
        if self.uso_final_mb > self.reservado_mb:
            raise ValueError(f"{self.nome}: uso_final_mb maior que reservado_mb")


def carregar_cenario(caminho):
    """Lê o JSON e devolve (ram_mb, lista de dicionários dos processos)."""
    with open(caminho, encoding="utf-8") as f:
        dados = json.load(f)
    return dados["ram_mb"], dados["processos"], dados.get("descricao", "")


def criar_processos(lista_dicts):
    """Cria objetos Processo NOVOS (cada configuração começa do zero)."""
    return [Processo(pid=i + 1, **d) for i, d in enumerate(lista_dicts)]


# =============================================================================
# 2. POLÍTICAS DE OVERCOMMIT  (decidem se uma RESERVA é aceita)
#    Todas recebem: o processo que pede, os processos ativos e a RAM total.
#    Todas devolvem: True (aceita) ou False (recusa o malloc).
# =============================================================================

def aceita_estrito(novo, ativos, ram_mb):
    """Sem overcommit: a soma de TODAS as reservas não pode passar da RAM."""
    ja_reservado = sum(p.reservado_mb for p in ativos)
    return ja_reservado + novo.reservado_mb <= ram_mb


def aceita_heuristico(novo, ativos, ram_mb):
    """Padrão do Linux: só recusa um pedido absurdo (maior que a RAM inteira)."""
    return novo.reservado_mb <= ram_mb


def aceita_liberado(novo, ativos, ram_mb):
    """Sempre aceita. Quem paga a conta é o OOM Killer (ou o travamento)."""
    return True


POLITICAS_OVERCOMMIT = {
    "estrito": aceita_estrito,
    "heuristico": aceita_heuristico,
    "liberado": aceita_liberado,
}


# =============================================================================
# 3. POLÍTICAS DE VÍTIMA  (decidem QUEM morre quando a RAM acaba)
#    Todas recebem os processos em execução e devolvem (vitima, justificativa).
#    Devolver None significa "não há ninguém que possa ser morto" (kernel panic).
# =============================================================================

def vitima_maior_uso(rodando, ram_mb, rng):
    """Mata quem usa mais RAM agora. Simples, mas ignora a importância do processo."""
    v = max(rodando, key=lambda p: p.uso_mb)
    return v, f"maior uso de RAM ({v.uso_mb} MB)"


def vitima_mais_recente(rodando, ram_mb, rng):
    """Mata o último que chegou (perde menos trabalho acumulado, mas libera pouco)."""
    v = max(rodando, key=lambda p: (p.inicio, p.pid))
    return v, f"mais recente (iniciou no tick {v.inicio})"


def vitima_aleatoria(rodando, ram_mb, rng):
    """Linha de base: sorteia. Serve para mostrar que as outras políticas importam."""
    v = rng.choice(sorted(rodando, key=lambda p: p.pid))
    return v, "sorteio"


def calcular_oom_score(p, ram_mb):
    """
    Versão simplificada da fórmula do Linux (oom_badness):
        score = (RAM usada / RAM total) * 1000  +  oom_score_adj
    Quanto maior o score, mais "merecedor" de morrer.
    O adj permite ao administrador proteger (negativo) ou sacrificar (positivo).
    """
    base = p.uso_mb * 1000 // ram_mb
    return max(0, base + p.oom_score_adj)


def vitima_oom_score(rodando, ram_mb, rng):
    """Inspirada no Linux: pondera o uso de memória pela importância (adj)."""
    # adj = -1000 significa "nunca mate este processo" (como o init/sshd)
    candidatos = [p for p in rodando if p.oom_score_adj > -1000]
    if not candidatos:
        return None, "todos os processos são imunes"
    v = max(candidatos, key=lambda p: (calcular_oom_score(p, ram_mb), p.uso_mb))
    return v, f"maior oom_score ({calcular_oom_score(v, ram_mb)})"


POLITICAS_VITIMA = {
    "maior_uso": vitima_maior_uso,
    "mais_recente": vitima_mais_recente,
    "aleatorio": vitima_aleatoria,
    "oom_score": vitima_oom_score,
}


# =============================================================================
# 4. MOTOR DA SIMULAÇÃO
# =============================================================================

class Simulador:
    def __init__(self, ram_mb, processos, overcommit, oom_ativo,
                 vitima=None, semente=42):
        self.ram_mb = ram_mb
        self.processos = processos
        self.aceita = POLITICAS_OVERCOMMIT[overcommit]
        self.oom_ativo = oom_ativo
        self.escolhe_vitima = POLITICAS_VITIMA[vitima] if vitima else None
        self.rng = random.Random(semente)  # semente fixa = resultado reprodutível

        self.travou = False
        self.eventos = []         # log legível de tudo que aconteceu
        self.historico = []       # série temporal para o gráfico
        self.pico_reservado = 0
        self.mortes = []          # tick de cada morte pelo OOM Killer

    # ---------- consultas auxiliares ----------
    def rodando(self):
        return [p for p in self.processos if p.estado == "rodando"]

    def uso_total(self):
        return sum(p.uso_mb for p in self.rodando())

    def reservado_total(self):
        return sum(p.reservado_mb for p in self.rodando())

    def log(self, tick, mensagem):
        self.eventos.append(f"[t={tick:02d}] {mensagem}")

    # ---------- as 4 etapas de cada tick ----------
    def _etapa_chegadas(self, tick):
        """Etapa 1: processos pedem memória e a política de overcommit decide."""
        for p in self.processos:
            if p.estado == "futuro" and p.chegada == tick:
                if self.aceita(p, self.rodando(), self.ram_mb):
                    p.estado, p.inicio = "rodando", tick
                    self.log(tick, f"ACEITO   {p.nome}: reservou {p.reservado_mb} MB "
                                   f"(RAM ainda vazia: só reserva de endereços)")
                else:
                    p.estado = "recusado"
                    self.log(tick, f"RECUSADO {p.nome}: malloc de {p.reservado_mb} MB "
                                   f"falhou (reservas somam {self.reservado_total()} MB)")
        self.pico_reservado = max(self.pico_reservado, self.reservado_total())

    def _etapa_tocar_paginas(self):
        """Etapa 2: page faults. A RAM só é consumida quando a página é tocada."""
        for p in self.rodando():
            p.uso_mb = min(p.uso_mb + p.crescimento_mb, p.uso_final_mb)
            p.ticks_executados += 1

    def _etapa_memoria(self, tick):
        """Etapa 3: a RAM estourou? Então OOM Killer (se ativo) ou travamento."""
        while self.uso_total() > self.ram_mb:
            if not self.oom_ativo:
                self._travar(tick)
                return
            vitima, motivo = self.escolhe_vitima(self.rodando(), self.ram_mb, self.rng)
            if vitima is None:
                self._travar(tick, "kernel panic: sem processo elegível para matar")
                return
            self.log(tick, f"OOM      RAM {self.uso_total()} MB > {self.ram_mb} MB. "
                           f"Vítima: {vitima.nome} ({motivo})")
            vitima.estado = "morto"
            vitima.uso_mb = 0  # a RAM dele volta para o sistema
            self.mortes.append(tick)

    def _travar(self, tick, motivo="RAM esgotada e sem OOM Killer: sistema travou"):
        self.travou = True
        self.log(tick, f"TRAVOU   {motivo}")
        for p in self.rodando():
            p.estado = "travado"

    def _etapa_termino(self, tick):
        """Etapa 4: quem completou a duração termina e devolve a memória."""
        for p in self.rodando():
            if p.ticks_executados >= p.duracao:
                p.estado = "concluido"
                p.uso_mb = 0
                self.log(tick, f"CONCLUIU {p.nome}: terminou e liberou a memória")

    # ---------- laço principal ----------
    def executar(self, max_ticks=500):
        tick = 0
        while tick < max_ticks and not self.travou:
            self._etapa_chegadas(tick)
            reservado = self.reservado_total()
            self._etapa_tocar_paginas()
            demanda = self.uso_total()          # quanto de RAM seria preciso
            self._etapa_memoria(tick)
            self._etapa_termino(tick)
            self.historico.append((tick, reservado, demanda, self.uso_total()))
            if all(p.estado not in ("futuro", "rodando") for p in self.processos):
                break
            tick += 1
        return self.metricas()

    # ---------- métricas ----------
    def metricas(self):
        ps = self.processos
        perdidos = [p for p in ps if p.estado in ("morto", "travado")]
        return {
            "aceitos": sum(p.estado != "recusado" for p in ps),
            "recusados": sum(p.estado == "recusado" for p in ps),
            "concluidos": sum(p.estado == "concluido" for p in ps),
            "mortos": sum(p.estado == "morto" for p in ps),
            "travou": self.travou,
            "pico_reservado_pct": round(100 * self.pico_reservado / self.ram_mb),
            "trabalho_perdido": sum(p.ticks_executados for p in perdidos),
            "criticos_perdidos": sum(p.oom_score_adj <= -500 for p in perdidos),
        }


# =============================================================================
# 5. CONFIGURAÇÕES COMPARADAS E RELATÓRIO
# =============================================================================

# (chave, rótulo, política de overcommit, OOM Killer ligado?, política de vítima)
CONFIGURACOES = [
    ("estrito",      "Estrito (sem overcommit)",        "estrito",    False, None),
    ("liberado",     "Liberado, SEM OOM Killer",        "liberado",   False, None),
    ("maior_uso",    "Heurístico + OOM: maior uso",     "heuristico", True,  "maior_uso"),
    ("mais_recente", "Heurístico + OOM: mais recente",  "heuristico", True,  "mais_recente"),
    ("aleatorio",    "Heurístico + OOM: aleatório",     "heuristico", True,  "aleatorio"),
    ("oom_score",    "Heurístico + OOM: oom_score",     "heuristico", True,  "oom_score"),
]


def rodar_configuracao(ram_mb, lista_dicts, config, semente):
    _, _, overcommit, oom_ativo, vitima = config
    sim = Simulador(ram_mb, criar_processos(lista_dicts), overcommit,
                    oom_ativo, vitima, semente)
    sim.executar()
    return sim


def imprimir_cabecalho(ram_mb, lista_dicts, descricao):
    reservado = sum(d["reservado_mb"] for d in lista_dicts)
    real = sum(d["uso_final_mb"] for d in lista_dicts)
    print("=" * 100)
    print(f"CENÁRIO: {descricao}")
    print(f"RAM: {ram_mb} MB | {len(lista_dicts)} processos | "
          f"soma das reservas: {reservado} MB ({100 * reservado // ram_mb}% da RAM) | "
          f"soma do uso real final: {real} MB ({100 * real // ram_mb}% da RAM)")
    print("=" * 100)


def imprimir_tabela(resultados):
    cab = (f"{'Configuração':<36}{'Aceit':>6}{'Recus':>6}{'Concl':>6}{'Mortos':>7}"
           f"{'Travou':>8}{'Reserv%':>9}{'Perdido':>9}{'Crít.perd':>10}")
    print(cab)
    print("-" * len(cab))
    for rotulo, m in resultados:
        print(f"{rotulo:<36}{m['aceitos']:>6}{m['recusados']:>6}{m['concluidos']:>6}"
              f"{m['mortos']:>7}{'SIM' if m['travou'] else 'não':>8}"
              f"{m['pico_reservado_pct']:>9}{m['trabalho_perdido']:>9}"
              f"{m['criticos_perdidos']:>10}")
    print()
    print("Legenda: Reserv% = pico de memória virtual reservada / RAM | "
          "Perdido = ticks de CPU gastos por processos mortos | "
          "Crít.perd = processos críticos (adj <= -500) perdidos")


def main():
    ap = argparse.ArgumentParser(description="Simulador de Overcommit + OOM Killer")
    ap.add_argument("cenario", help="arquivo JSON do cenário")
    ap.add_argument("--detalhar", choices=[c[0] for c in CONFIGURACOES],
                    help="imprime o log tick a tick de uma configuração")
    ap.add_argument("--semente", type=int, default=42,
                    help="semente do sorteio (política aleatória)")
    args = ap.parse_args()

    ram_mb, lista_dicts, descricao = carregar_cenario(args.cenario)
    imprimir_cabecalho(ram_mb, lista_dicts, descricao)

    resultados, detalhe = [], None
    for config in CONFIGURACOES:
        sim = rodar_configuracao(ram_mb, lista_dicts, config, args.semente)
        resultados.append((config[1], sim.metricas()))
        if config[0] == args.detalhar:
            detalhe = (config[1], sim.eventos)

    imprimir_tabela(resultados)

    if detalhe:
        print(f"\nLOG DETALHADO: {detalhe[0]}")
        print("-" * 100)
        print("\n".join(detalhe[1]))


if __name__ == "__main__":
    main()
