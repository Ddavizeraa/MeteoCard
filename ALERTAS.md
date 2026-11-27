# Alertas oficiais do MeteoCard

O site continua estático. O GitHub Actions consulta as fontes a cada 15 minutos, monta `alerts.json` e publica a página novamente. O navegador só lê esse arquivo; ele não acessa os feeds diretamente. Assim, a página não depende de CORS e não precisa de chaves ou dados de login.

## Fontes e condições

- **INMET:** o [portal oficial](https://portal.inmet.gov.br/noticias/saiba-como-acessar-os-dados-meteorol%C3%B3gicos-dispon%C3%ADveis-no-site-do-inmet) liga para o feed Alert-AS e informa que os dados são públicos e gratuitos; também declara que o uso e a aplicação são responsabilidade de quem os utiliza. O MeteoCard mostra atribuição e link para o aviso original.
- **Defesa Civil:** a [OMM lista o feed CAP do IDAP](https://alertingauthority.wmo.int/authorities.php?recId=333) como feed da Secretaria Nacional de Defesa Civil. A [Portaria MIDR nº 2.458/2026](https://www.in.gov.br/web/dou/-/portaria-midr-n-2.458-de-30-de-julho-de-2026-722992232), art. 10, diz que os alertas são armazenados em CAP e permanecem públicos para consulta. Isso não é uma licença aberta específica para republicar todo o texto; por isso, o MeteoCard mostra só os campos estruturados do aviso — emissor, evento, severidade, área e horários — com atribuição e link ao portal IDAP. O feed representa alertas enviados pelo IDAP; ele não garante que todo aviso local esteja publicado ali.
- **Alerta! ES:** o [portal estadual](https://alerta.es.gov.br/) informa que a cópia de seu conteúdo depende de autorização expressa. Por isso, ele aparece como link oficial de consulta e não é copiado pelo automatizador.

## Publicação

1. Coloque estes arquivos na raiz do repositório que contém `index.html`.
2. No GitHub, abra **Settings → Pages** e selecione **GitHub Actions** como origem de publicação.
3. Execute **Actions → Refresh official weather alerts → Run workflow** uma vez. Depois, o agendamento roda a cada 15 minutos.

Não é necessário criar nenhum segredo ou token. A primeira execução e qualquer falha de fonte aparecem como estados próprios. A página não trata falha de consulta como “nenhum alerta”. Dados com atualização atrasada não são apresentados como vigentes.

## Limites

- O GitHub pode atrasar a execução programada; o painel informa quando a última consulta está atrasada.
- Os alertas exibidos são um resumo técnico, não substituem mensagens da Defesa Civil, SMS 40199, avisos oficiais ou serviços de emergência.
- O filtro reconhece município pelo texto da área e pelo polígono CAP quando há coordenadas configuradas. Cariacica (ES) é a localidade inicial; para outras cidades, o filtro usa o nome exato informado no campo de área do alerta.
- A previsão continua vindo do Open-Meteo e representa estimativas de modelos, não medições de uma estação local.
