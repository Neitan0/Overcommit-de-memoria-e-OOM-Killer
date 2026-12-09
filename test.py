"""Demonstração de overcommit e OOM Killer. Execute com python3 test.py."""

from dataclasses import dataclass
from math import ceil
from random import Random
from time import sleep

REGRA_OVERCOMMIT = "heuristico"  # estrito, heuristico, liberado
REGRA_OOM = "maior_uso"  # oom_score, maior_uso, mais_recente, aleatorio
RAM_MB = 2058
PAUSA_TICK = 1
PAUSA_OOM = 1.2

# Nome, chegada, pedido em MB, uso máximo em MB, crescimento por passo, duração, ajuste OOM.
CENARIO = (
    ("postgres", 0, 1200, 800, 200, 20, -900),
    ("navegador", 1, 1000, 600, 100, 15, 0),
    ("vazamento", 2, 2000, 2000, 150, 25, 0),
    ("worker1", 3, 300, 200, 50, 10, 0),
    ("worker2", 5, 300, 200, 50, 10, 0),
    ("worker3", 7, 300, 200, 50, 10, 0),
)


@dataclass
class Processo:
    nome: str
    chegada: int
    pedido_mb: int
    maximo_mb: int
    crescimento_mb: int
    duracao: int
    ajuste_oom: int
    estado: str = "futuro"
    uso_mb: int = 0


def aceita_reserva(pedido_mb, reservado_mb):
    if REGRA_OVERCOMMIT == "estrito":
        return reservado_mb + pedido_mb <= RAM_MB
    if REGRA_OVERCOMMIT == "heuristico":
        return pedido_mb <= RAM_MB
    return True


def pontuacao_oom(processo):
    return max(0, processo.uso_mb * 1000 // RAM_MB + processo.ajuste_oom)


def escolher_vitima(ativos, sorteio):
    if REGRA_OOM == "maior_uso":
        return max(ativos, key=lambda p: p.uso_mb), "maior uso de RAM"
    if REGRA_OOM == "mais_recente":
        return max(reversed(ativos), key=lambda p: p.chegada), "chegada mais recente"
    if REGRA_OOM == "aleatorio":
        return sorteio.choice(ativos), "sorteio"

    candidatos = [p for p in ativos if p.ajuste_oom > -1000]
    vitima = max(candidatos, key=lambda p: (pontuacao_oom(p), p.uso_mb), default=None)
    if vitima is None:
        return None, "sem processos elegíveis"
    return vitima, f"maior oom_score ({pontuacao_oom(vitima)})"


def mostrar_painel(processos, tick, total_mb, rotulo):
    print(f"\nPasso {tick:02d}  |  {rotulo}")
    print(f"{'Processo':<12} {'Estado':<11} {'Pedido MB':>10} {'Uso MB':>7} {'Ajuste OOM':>10}")
    for p in processos:
        print(f"{p.nome:<12} {p.estado:<11} {p.pedido_mb:>10} {p.uso_mb:>7} {p.ajuste_oom:>+10}")

    reservado_mb = sum(p.pedido_mb for p in processos if p.estado == "rodando")
    print(f"Memória virtual reservada pelos processos ativos: {reservado_mb} MB")
    largura = 30
    preenchido = min(total_mb, RAM_MB) * largura // RAM_MB
    excesso = ceil(max(0, total_mb - RAM_MB) * largura / RAM_MB)
    barra = "#" * preenchido + "." * (largura - preenchido)
    print(f"RAM [{barra}]{'!' * excesso} {total_mb} / {RAM_MB} MB", flush=True)


def main():
    if REGRA_OVERCOMMIT not in ("estrito", "heuristico", "liberado"):
        raise SystemExit("REGRA_OVERCOMMIT inválida. Use estrito, heuristico ou liberado.")
    if REGRA_OOM not in ("oom_score", "maior_uso", "mais_recente", "aleatorio"):
        raise SystemExit("REGRA_OOM inválida. Use oom_score, maior_uso, mais_recente ou aleatorio.")

    processos = [Processo(*dados) for dados in CENARIO]
    ativos = []
    sorteio = Random(42)
    print(f"{RAM_MB} MB de RAM simulada | Overcommit: {REGRA_OVERCOMMIT} | OOM: {REGRA_OOM}")
    print("Na barra, ] marca o limite da RAM e ! marca o excesso.")

    for tick in range(max(p.chegada + p.duracao for p in processos)):
        # Primeiro chegam os pedidos de reserva. Depois os processos usam mais RAM.
        for p in processos:
            if p.chegada == tick:
                reservado_mb = sum(ativo.pedido_mb for ativo in ativos)
                if aceita_reserva(p.pedido_mb, reservado_mb):
                    p.estado = "rodando"
                    ativos.append(p)
                    print(f"Overcommit · {p.nome}: reserva de {p.pedido_mb} MB aceita.")
                else:
                    p.estado = "recusado"
                    print(f"Overcommit · {p.nome}: reserva de {p.pedido_mb} MB recusada.")

        for p in ativos:
            p.uso_mb = min(p.uso_mb + p.crescimento_mb, p.maximo_mb)
        demanda = sum(p.uso_mb for p in ativos)
        mostrar_painel(processos, tick, demanda, "Demanda de RAM")

        # Se a demanda exceder a RAM, encerra processos até voltar ao limite.
        if demanda > RAM_MB:
            print(f"Limite excedido em {demanda - RAM_MB} MB.", flush=True)
            sleep(PAUSA_OOM)
            while demanda > RAM_MB:
                vitima, motivo = escolher_vitima(ativos, sorteio)
                if vitima is None:
                    print(f"OOM Killer · {motivo}. A simulação parou.")
                    return
                liberado_mb = vitima.uso_mb
                vitima.estado, vitima.uso_mb = "morto", 0
                ativos.remove(vitima)
                demanda -= liberado_mb
                print(f"OOM Killer · encerrou {vitima.nome} ({motivo}). Liberou {liberado_mb} MB.")
            mostrar_painel(processos, tick, demanda, "RAM após o OOM Killer")
            sleep(PAUSA_OOM)
        else:
            sleep(PAUSA_TICK)

        for p in ativos[:]:
            if tick + 1 == p.chegada + p.duracao:
                p.estado, p.uso_mb = "concluido", 0
                ativos.remove(p)
        if not ativos and all(p.estado != "futuro" for p in processos):
            break

    concluidos = sum(p.estado == "concluido" for p in processos)
    recusados = sum(p.estado == "recusado" for p in processos)
    mortos = sum(p.estado == "morto" for p in processos)
    print(f"\nFim da simulação | {concluidos} concluídos | {recusados} recusados | {mortos} encerrados pelo OOM")


if __name__ == "__main__":
    main()
