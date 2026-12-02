# MeteoCard

Painel estático com previsão horária via Open-Meteo e resumos automáticos de alertas do INMET e da Defesa Civil (IDAP).

## Abrir no VS Code

1. Baixe e descompacte `MeteoCard_GitHub.zip`.
2. No VS Code, escolha **Arquivo → Abrir Pasta** e selecione a pasta `MeteoCard_GitHub`.
3. Para criar um repositório novo, conecte sua conta GitHub no VS Code e use **Controle do Código-Fonte → Publicar no GitHub**. Se já tiver um repositório, copie o conteúdo desta pasta para a raiz dele.

## Publicar no GitHub Pages

1. Envie os arquivos ao repositório. Mantenha a pasta `.github/workflows` junto com `index.html` e `alerts.json`.
2. No GitHub, abra **Settings → Pages** e escolha **GitHub Actions** como origem.
3. Abra **Actions → Refresh official weather alerts → Run workflow** para fazer a primeira publicação. O fluxo repetirá a consulta a cada 15 minutos.

O fluxo não precisa de tokens ou segredos. Os avisos aparecem com fonte, severidade, área afetada e horários. Quando uma fonte falha ou fica desatualizada, a página informa isso e não apresenta a situação como “sem alertas”.

Consulte [ALERTAS.md](ALERTAS.md) para fontes, condições de uso e limites.


## MeteoCard 0.25

- Preserva o último resultado válido de cada fonte por até 2 horas quando uma consulta falha.
- Um resultado válido sem avisos substitui corretamente o estado anterior por uma lista vazia.
- O painel identifica resultados retidos e avisa que eles não confirmam a situação atual.
- A publicação inclui também a pasta `meteoradar/`.
- Agendamento do Actions deslocado para os minutos 7, 22, 37 e 52 de cada hora. O GitHub ainda pode atrasar execuções agendadas.
