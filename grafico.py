#!/usr/bin/env python3
"""
Gera um gráfico (PNG) da memória ao longo do tempo para UMA configuração.
Útil para os slides: mostra o abismo entre memória RESERVADA e memória REAL,
e o momento em que o OOM Killer entra em ação.

Requer matplotlib:  pip install matplotlib

Uso:
    python3 grafico.py cenarios/aposta_falha.json oom_score
    (as chaves de configuração são: estrito, liberado, maior_uso,
     mais_recente, aleatorio, oom_score)
"""

import sys

import matplotlib.pyplot as plt

from simulador import CONFIGURACOES, carregar_cenario, rodar_configuracao


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)

    caminho, chave = sys.argv[1], sys.argv[2]
    ram_mb, lista_dicts, descricao = carregar_cenario(caminho)
    config = next(c for c in CONFIGURACOES if c[0] == chave)
    sim = rodar_configuracao(ram_mb, lista_dicts, config, semente=42)

    ticks = [h[0] for h in sim.historico]
    reservado = [h[1] for h in sim.historico]
    demanda = [h[2] for h in sim.historico]   # RAM necessária ANTES do OOM agir
    uso = [h[3] for h in sim.historico]       # RAM realmente usada DEPOIS

    plt.figure(figsize=(9, 5))
    plt.plot(ticks, reservado, "--", label="Memória virtual reservada (malloc)")
    plt.plot(ticks, demanda, label="RAM demandada (páginas tocadas)")
    plt.plot(ticks, uso, label="RAM efetivamente usada")
    plt.axhline(ram_mb, color="red", linewidth=2, label=f"RAM física ({ram_mb} MB)")
    for t in sim.mortes:
        plt.axvline(t, color="black", linestyle=":", alpha=0.6)
    if sim.mortes:
        plt.plot([], [], color="black", linestyle=":", label="OOM Killer agiu")

    plt.title(f"{descricao}\n{config[1]}", fontsize=10)
    plt.xlabel("Tempo (ticks)")
    plt.ylabel("Memória (MB)")
    plt.legend(fontsize=8)
    plt.grid(alpha=0.3)
    plt.tight_layout()

    saida = f"grafico_{chave}.png"
    plt.savefig(saida, dpi=150)
    print(f"Gráfico salvo em {saida}")


if __name__ == "__main__":
    main()
