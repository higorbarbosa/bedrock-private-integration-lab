# Hands-on | Integração privada com Amazon Bedrock, AWS PrivateLink e Amazon SQS

[English](README.md) · **LegacyBridge** · AIP-C01 · Task 2.3 · Skill 2.3.1

Um sistema pode ganhar recursos de IA generativa mesmo que sua interface seja a mesma há anos. Antes de escolher o modelo, vale decidir onde traduzir as mensagens, quanto tempo o sistema de origem precisa esperar e por qual rede o consumidor vai acessar o modelo.

## Conhecendo o LegacyBridge

O LegacyBridge ajuda a equipe financeira a investigar diferenças no fechamento do mês sem mudar o ERP. A aplicação recebe o XML que o sistema já exporta, calcula a diferença entre o valor previsto e o lançado e usa o Nova Micro para classificar a observação que acompanha o registro.

Um lançamento de valor zero significa que o cliente não pagou? Talvez o pagamento tenha sido compensado depois do fechamento. A observação ajuda a decidir o que investigar, mas a aplicação não altera o livro contábil.

Vamos simular o ERP no CloudShell e enviar 30 registros. Depois de interromper e restaurar a conexão privada, você vai recuperar apenas o registro que falhou. O painel local reproduz os resultados para facilitar a conferência.

![O painel local abre com os dados da execução registrada.](images/shot1.png)

*O painel local abre com os dados da execução registrada.*

## Arquitetura implantada pelo CloudFormation

![Acompanhe uma divergência do ERP até a tabela de revisão.](architecture/flow-pt.png)

*Acompanhe uma divergência do ERP até a tabela de revisão.*

1. O CloudShell simula o ERP. O SDK invoca uma função Lambda com um envelope SOAP 1.1. Usamos um formato XML restrito, sem servidor HTTP ou WSDL.
2. O adaptador calcula a diferença em centavos e publica um evento Variance no EventBridge.
3. Uma regra combina a origem `legacy.erp` com o tipo `Variance` e encaminha o evento para uma fila SQS padrão.
4. Falhas repetidas de processamento levam a mensagem à fila de mensagens mortas (DLQ).
5. O serviço Lambda consulta a fila fora da função. O mapeamento entrega um registro por invocação e limita a concorrência a duas invocações.
6. Na sub-rede isolada, o DNS privado resolve o endereço do Bedrock Runtime para um endpoint de interface. O grupo de segurança do endpoint aceita HTTPS do grupo do consumidor.
7. O consumidor chama o Nova Micro. A permissão IAM exige o endpoint do lab por meio de `aws:SourceVpce`.
8. As leituras e gravações condicionais usam um endpoint de gateway do DynamoDB. A sub-rede dispensa NAT Gateway.
9. O CloudWatch Logs registra os resultados. O X-Ray coleta amostras das invocações.

<details><summary>Mermaid</summary>

```mermaid
flowchart LR
 ERP --> Adapter --> EventBridge --> SQS
 SQS --> DLQ
 SQS --> Worker --> PrivateLink --> Bedrock
 Worker --> Gateway --> DynamoDB
 Worker --> CloudWatch
```

</details>

## Como estender a integração ao datacenter

![Exercício de arquitetura. O lab não provisiona circuito Direct Connect nem infraestrutura híbrida.](architecture/hybrid-pt.png)

*Exercício de arquitetura. O lab não provisiona circuito Direct Connect nem infraestrutura híbrida.*

1. O ERP envia SOAP sobre TLS pelo Direct Connect.
2. Uma interface virtual de trânsito e um Direct Connect Gateway dão acesso ao Transit Gateway.
3. Configure rotas de ida e volta entre a conexão da VPC e o endpoint execute-api.
4. Restrinja a API REST privada ao endpoint autorizado e autentique o cliente.
5. Mapeie o corpo HTTP para o adaptador e converta o recibo em resposta HTTP.
6. O consumidor usa outro endpoint, próprio do Bedrock Runtime.
7. Restrinja a permissão de inferência a esse caminho.
8. Antes de testar o passo 1, configure o encaminhamento condicional de DNS para os endpoints de entrada do Route 53 Resolver. Planeje conexões redundantes e endpoints em várias zonas.

## Pré-requisitos

- Conta AWS de testes em **us-east-1** com acesso à invocação regional direta do Amazon Nova Micro, CloudShell, Python 3, Boto3, Git e jq.
- Permissões para criar e excluir os recursos de [stack.py](stack.py), inclusive endpoints de VPC e funções IAM com PassRole. Você também precisa invocar Lambda, alterar regras de segurança, acessar o DynamoDB, iniciar o redrive no SQS e consultar CloudWatch Logs e X-Ray.
- Reserve de 45 a 60 minutos mais a limpeza de rede. Estime US$ 1 para uma execução curta. O endpoint de interface cobra por zona e arredonda frações de hora para cima. Deixar a stack ativa gera cobrança.

#### Conhecendo a estrutura do projeto

📂 **bedrock-private-integration-lab/**<br>
├─ 📄 [`stack.py`](stack.py) — define a rede privada<br>
├─ 📄 [`code/adapter.py`](code/adapter.py) — adapta eventos do ERP<br>
└─ 📄 [`code/worker.py`](code/worker.py) — processa mensagens da fila

☁️ **O que vamos criar na AWS?**

A implantação começa com `lab.py deploy`. O EventBridge envia eventos ao SQS. A Lambda processa as mensagens com endpoints privados na VPC. O DynamoDB guarda resultados e uma DLQ isola falhas.

**Opção offline** · Clone o projeto no computador, execute `python3 dashboard.py` e abra `legacybridge.html` no navegador. As imagens combinam esse painel local, gerado com [sample.json](sample.json), e capturas do CloudShell. Para explorar os dados gravados, você dispensa credenciais AWS.

## Passo a passo

### 1. Implante a infraestrutura na Virgínia do Norte

No console AWS, selecione Norte da Virgínia e abra o CloudShell na barra superior. Use uma pasta nova a cada execução. Preserve o arquivo oculto .legacybridge até a limpeza.

```bash
git clone https://github.com/higorbarbosa/bedrock-private-integration-lab.git lb231
cd lb231
ls -1
```

Confira se a listagem inclui `stack.py`. Se faltar, confira a pasta com `pwd` antes de continuar.

```bash
python3 -u lab.py deploy
python3 lab.py inventory
```

![O CloudShell baixa o projeto e inicia a implantação.](images/aws1.png)

*O CloudShell baixa o projeto e inicia a implantação.*

![Confira CREATE_COMPLETE no consumidor, nos endpoints e no mapeamento.](images/aws11.png)

*Confira CREATE_COMPLETE no consumidor, nos endpoints e no mapeamento.*

Aguarde a conclusão. A interface de rede pode levar alguns minutos. Se houver falha, rode `python3 lab.py events`, confira cotas e permissões e siga a limpeza.

### 2. Teste o caminho privado

```bash
python3 -u lab.py network
```

O script consulta o IP do endpoint e as rotas, testa a porta 443 e chama Converse. Ele remove temporariamente a regra de entrada do lab e a restaura em um bloco finally. Espere terminar antes de enviar o lote.

![O DNS privado permanece habilitado durante o teste.](images/aws5.png)

*O DNS privado permanece habilitado durante o teste.*

![Localize a rota local e a lista de prefixos do DynamoDB.](images/shot7.png)

*Localize a rota local e a lista de prefixos do DynamoDB.*

![O endereço resolvido pela função coincide com o IP da interface privada.](images/shot8.png)

*O endereço resolvido pela função coincide com o IP da interface privada.*

![Mesmo com timeout no TCP, o DNS funciona.](images/shot9.png)

*Mesmo com timeout no TCP, o DNS funciona.*

![Compare as duas chamadas bem-sucedidas com a tentativa bloqueada.](images/aws9.png)

*Compare as duas chamadas bem-sucedidas com a tentativa bloqueada.*

![Após restaurar a regra, confira OPEN e a resposta do modelo.](images/shot10.png)

*Após restaurar a regra, confira OPEN e a resposta do modelo.*

### 3. Converta o lote do ERP

```bash
python3 -u lab.py burst
```

Dez threads enviam 30 lançamentos fictícios depois de um teste inválido. Execute uma vez. Assim que o terminal voltar, inicie o próximo comando para acompanhar a mensagem com falha.

```bash
python3 -u lab.py recover
```

![Compare os 12.000 centavos previstos com cada lançamento.](images/shot2.png)

*Compare os 12.000 centavos previstos com cada lançamento.*

![Leia a primeira observação no corpo SOAP.](images/shot3.png)

*Leia a primeira observação no corpo SOAP.*

![O valor contabilizado menos o previsto dá uma diferença positiva de 12.000 centavos.](images/shot4.png)

*O valor contabilizado menos o previsto dá uma diferença positiva de 12.000 centavos.*

![O ID do lançamento liga o XML ao recibo do adaptador.](images/aws12.png)

*O ID do lançamento liga o XML ao recibo do adaptador.*

![400 e 202 são campos da resposta Lambda. O 202 confirma o aceite pelo barramento.](images/shot5.png)

*400 e 202 são campos da resposta Lambda. O 202 confirma o aceite pelo barramento.*

![Mesmo aceito pelo barramento, um evento de outro tipo ficaria fora da regra.](images/shot6.png)

*Mesmo aceito pelo barramento, um evento de outro tipo ficaria fora da regra.*

![Guarde os dois identificadores para investigar falhas.](images/shot11.png)

*Guarde os dois identificadores para investigar falhas.*

### 4. Interprete o acúmulo na fila

![Após 16 segundos, já havia 29 resultados no DynamoDB.](images/aws8.png)

*Após 16 segundos, já havia 29 resultados no DynamoDB.*

![Os contadores do SQS são aproximados e podem demorar para refletir as gravações.](images/shot12.png)

*Os contadores do SQS são aproximados e podem demorar para refletir as gravações.*

Com um registro por lote, duas invocações concorrentes limitam o trabalho simultâneo. A vazão ainda depende da duração de cada chamada. Compare a espera na fila com o tempo da chamada ao modelo antes de aumentar a concorrência.

![O redrive renova o horário de entrada na fila. A espera anterior do item recuperado fica fora do gráfico.](images/shot13.png)

*O redrive renova o horário de entrada na fila. A espera anterior do item recuperado fica fora do gráfico.*

![O item 00 simula dois erros 429 locais antes da chamada real. A espera aleatória distribui as tentativas.](images/shot14.png)

*O item 00 simula dois erros 429 locais antes da chamada real. A espera aleatória distribui as tentativas.*

### 5. Recupere o lançamento pendente

![O total permanece em 29 enquanto uma mensagem está em processamento.](images/aws10.png)

*O total permanece em 29 enquanto uma mensagem está em processamento.*

O lançamento 29 depende de uma referência que omitimos de propósito. Com timeout de 15 segundos na função, os 90 segundos de invisibilidade dão margem para novas tentativas. Após duas entregas sem sucesso, o SQS isola a mensagem. Essa etapa leva alguns minutos.

![As duas falhas acontecem antes da inferência.](images/shot15.png)

*As duas falhas acontecem antes da inferência.*

![Os contadores mostram duas entregas do mesmo lançamento.](images/aws15.png)

*Os contadores mostram duas entregas do mesmo lançamento.*

O script aguarda uma mensagem visível na DLQ e 29 resultados. Ele grava um marcador de correção no DynamoDB e inicia um redrive real para a fila de origem, limitado a uma mensagem por segundo. Em produção, investigue e corrija a dependência antes de reenviar.

![Confira a tarefa de redrive e o identificador do lançamento.](images/shot16.png)

*Confira a tarefa de redrive e o identificador do lançamento.*

![O registro recuperado preserva o ID do lançamento original.](images/aws13.png)

*O registro recuperado preserva o ID do lançamento original.*

### 6. Revise as classificações

![Possível duplicidade. Compare as referências das faturas.](images/shot17.png)

*Possível duplicidade. Compare as referências das faturas.*

![Liquidação após o fechamento. Confira a data.](images/shot18.png)

*Liquidação após o fechamento. Confira a data.*

![Tarifa desconhecida. Confira o comprovante.](images/shot19.png)

*Tarifa desconhecida. Confira o comprovante.*

![As categorias orientam por onde começar a revisão.](images/shot20.png)

*As categorias orientam por onde começar a revisão.*

**Entrega e qualidade são métricas diferentes.** Os 30 lançamentos chegaram à tabela. Se usamos as três categorias previstas pelo gerador como gabarito, o modelo acertou 20 de 30. Todos os dez relatos sobre pagamentos após o fechamento receberam `OTHER` em vez de `TIMING`. Como exercício, defina cada classe no prompt e teste com outras frases antes de usar as sugestões em produção. Os relatos deste lote repetem apenas três frases.

![As 30 classificações salvas consumiram 1.110 tokens, sem contar as sondas de rede.](images/shot21.png)

*As 30 classificações salvas consumiram 1.110 tokens, sem contar as sondas de rede.*

![Compare o tempo do modelo com o tempo total, que inclui a correção.](images/shot22.png)

*Compare o tempo do modelo com o tempo total, que inclui a correção.*

No item 00, o consumidor esperou 44 e 79 ms antes de uma chamada Converse de 424 ms. Os 3.092 ms entre a entrada na fila e o início do processamento pesaram mais. A gravação condicional protege o resultado, mas entregas duplicadas simultâneas ainda podem gerar chamadas adicionais ao modelo.

### 7. Concilie logs, traces e resultados

```bash
python3 lab.py audit
```

![Na primeira consulta, a DLQ ainda indicava uma mensagem visível apesar dos 30 resultados.](images/aws14.png)

*Na primeira consulta, a DLQ ainda indicava uma mensagem visível apesar dos 30 resultados.*

![Pesquise o ID retido no grupo de logs do consumidor no CloudWatch Logs.](images/shot23.png)

*Pesquise o ID retido no grupo de logs do consumidor no CloudWatch Logs.*

![Nesta execução, o X-Ray retornou 30 traces correspondentes. A amostragem varia.](images/shot24.png)

*Nesta execução, o X-Ray retornou 30 traces correspondentes. A amostragem varia.*

Repita a auditoria depois que os contadores estabilizarem. Confira os IDs únicos na tabela porque o consumidor registra a classificação antes da gravação condicional. Exporte o relatório antes de excluir a stack.

```bash
python3 lab.py audit
python3 verify.py run.json
realpath run.json
```

![Na leitura seguinte, as duas filas estavam sem mensagens visíveis ou em processamento.](images/aws16.png)

*Na leitura seguinte, as duas filas estavam sem mensagens visíveis ou em processamento.*

No CloudShell, escolha **Actions → Download file** e cole o caminho absoluto. Na cópia local do projeto, execute `python3 dashboard.py /caminho/run.json` e abra legacybridge.html. Navegue pelas etapas no menu lateral.

![Confira se cada ID enviado tem um resultado salvo.](images/shot25.png)

*Confira se cada ID enviado tem um resultado salvo.*

### 8. Remova a stack

```bash
python3 -u lab.py destroy
```

Execute na pasta original do CloudShell, inclusive se algum teste falhar. Aguarde DELETE_COMPLETE antes de remover a pasta. As interfaces de rede do Lambda podem atrasar a exclusão. Se houver interrupção, localize a stack legacybridge correspondente no CloudFormation e confira falhas em Events. Métricas e traces seguem a retenção da AWS.

![Enquanto a função é removida, alguns recursos ainda aguardam a liberação da rede.](images/aws17.png)

*Enquanto a função é removida, alguns recursos ainda aguardam a liberação da rede.*

## Dicas para o exame

- **Conectividade** · Um IP privado confirma a resolução de nomes. Verifique TCP, política do endpoint e IAM separadamente.
- **Controle de vazão** · Limite a concorrência na origem de eventos. Use jitter para throttling temporário e DLQ para falhas persistentes.
- **Entrega** · A entrega do EventBridge ao destino e as tentativas do consumidor SQS são etapas distintas. A DLQ do lab cobre a segunda.

## Resumo

O ERP manteve seu contrato XML. Testamos o caminho privado separadamente da entrega das mensagens e conciliamos os 30 lançamentos recuperando apenas um.

## Referências

[Bedrock PrivateLink](https://docs.aws.amazon.com/bedrock/latest/userguide/vpc-interface-endpoints.html) · [Lambda + SQS](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html) · [Redrive](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-configure-dead-letter-queue-redrive.html) · [PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/) · [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/)
