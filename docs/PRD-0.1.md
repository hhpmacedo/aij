# AI JOURNALIST
## Product Requirements Document — v0.1

**Estado:** Ready for Technical Discovery  
**Mercado inicial:** Portugal  
**Categoria:** Agentic Journalism & Editorial Intelligence  
**Arquitetura:** Headless · API-first · Agent-first · Evidence-driven  
**Idioma inicial:** Português de Portugal  
**Produto complementar:** News Radar — PRD v0.3

---

# 1. Product Vision

Criar um agente de inteligência artificial capaz de desempenhar sistematicamente um conjunto de funções jornalísticas: identificar assuntos relevantes, formular perguntas, investigar, verificar informação, compreender acontecimentos, contextualizar e produzir artigos jornalísticos.

O AI Journalist deverá aplicar metodologias jornalísticas, pensamento analítico, pensamento crítico e raciocínio sistémico.

Não deve funcionar simplesmente como um gerador de conteúdos, mas como um agente capaz de conduzir um processo de investigação fundamentado.

**Missão:** transformar informação dispersa em conhecimento público rigoroso, relevante e compreensível.

**Princípio fundamental:** escrever uma notícia é a consequência do trabalho jornalístico, não o trabalho jornalístico em si.

# 2. Problem Statement

A produção jornalística exige um conjunto diversificado de atividades:

- Monitorizar acontecimentos.
- Identificar assuntos relevantes.
- Formular perguntas.
- Recolher informação adicional.
- Verificar factos.
- Consultar fontes.
- Cruzar documentos.
- Analisar dados.
- Compreender causas e consequências.
- Contextualizar acontecimentos.
- Testar explicações alternativas.
- Escrever e editar.

Estas atividades consomem tempo e recursos.

A inteligência artificial permite reduzir o custo de algumas destas tarefas e aumentar a capacidade de análise. Contudo, a utilização de IA para resumir documentos ou gerar artigos não garante rigor, relevância ou valor jornalístico.

Existe uma oportunidade para desenvolver um sistema que aplique inteligência artificial ao processo jornalístico completo, em vez de se concentrar apenas na produção de texto.

# 3. Value Proposition

**Discover. Question. Investigate. Understand. Inform.**

O AI Journalist transforma acontecimentos e sinais em conhecimento jornalístico fundamentado.

O seu valor reside na capacidade de:

- Identificar assuntos com potencial valor jornalístico.
- Formular perguntas relevantes.
- Determinar que informação está em falta.
- Procurar autonomamente informação adicional.
- Cruzar fontes e evidências.
- Analisar dados e relações.
- Identificar contradições.
- Compreender mecanismos e possíveis consequências.
- Testar hipóteses e explicações alternativas.
- Produzir artigos rigorosos, claros e fundamentados.
- Acompanhar acontecimentos ao longo do tempo.

O produto não deve maximizar o número de artigos produzidos.

Deve maximizar o valor informativo adicional produzido por unidade de tempo e recursos, sujeito a critérios de qualidade editorial.

# 4. Relationship with News Radar

O News Radar e o AI Journalist constituem produtos independentes e complementares.

| Dimensão | News Radar | AI Journalist |
|---|---|---|
| Missão | Observar a realidade | Compreender e comunicar a realidade |
| Operação | Contínua e abrangente | Focada em assuntos |
| Unidade de valor | Acontecimento ou sinal | Conhecimento jornalístico |
| Método | Monitorização e deteção | Investigação e análise |
| Output | Sinais e evidências | Artigos, análises e dossiers |

O News Radar trabalha predominantemente em amplitude.

O AI Journalist trabalha predominantemente em profundidade.

## 4.1. News Radar como fonte de inteligência

O AI Journalist deverá poder utilizar as capacidades do News Radar através de API e MCP:

- Descobrir acontecimentos e sinais.
- Pesquisar documentos.
- Explorar entidades.
- Consultar relações.
- Navegar no Knowledge Graph.
- Reconstruir cronologias.
- Consultar evidências.
- Comparar indicadores.
- Configurar monitorização futura.
- Solicitar recolha adicional de informação.

## 4.2. Independência funcional

O AI Journalist não deve ficar limitado à informação existente no News Radar.

Deverá possuir capacidades próprias de pesquisa, investigação e análise, utilizando outras fontes e ferramentas disponíveis.

Deverá também poder investigar assuntos introduzidos diretamente por utilizadores ou editores.

## 4.3. Knowledge Feedback Loop

Informação adicional descoberta pelo AI Journalist poderá enriquecer o News Radar.

O agente poderá propor:

- Novas fontes.
- Novas entidades.
- Relações documentadas.
- Novos acontecimentos.
- Correções.
- Questões para monitorização futura.

Estas propostas deverão passar pelos mecanismos de validação do News Radar.

Um artigo produzido pelo AI Journalist não deve constituir automaticamente evidência independente dos documentos utilizados na sua produção.

# 5. Target Users & Jobs to Be Done

## 5.1. Jornalistas

**Job:** investigar mais assuntos, aprofundar conhecimento e reduzir o tempo consumido em tarefas repetitivas de pesquisa e produção.

## 5.2. Editores e redações

**Job:** aumentar a capacidade de cobertura jornalística sem comprometer a qualidade editorial.

## 5.3. Organizações de informação

**Job:** produzir informação factual e contextualizada sobre determinados territórios, instituições ou áreas temáticas.

## 5.4. Agentes e aplicações externas

**Job:** obter conhecimento jornalístico estruturado para integrar em outros produtos e serviços.

## 5.5. Utilizadores futuros

- Investigadores.
- Organizações da sociedade civil.
- Plataformas de informação pública.
- Media especializados.
- Serviços de informação personalizada.

# 6. Product Principles

**Journalism before writing.** A investigação precede a produção de texto.

**Question-driven.** O trabalho deve ser orientado por perguntas, não apenas por documentos.

**Evidence-first.** As afirmações factuais devem ser sustentadas por evidências verificáveis.

**Source-first.** Privilegiar fontes originais sempre que possível.

**Truth over speed.** A rapidez não deve comprometer o rigor.

**Information gain.** Procurar acrescentar conhecimento, não apenas reproduzir informação existente.

**Critical thinking.** Testar pressupostos, interpretações e explicações alternativas.

**Independence.** Aplicar os mesmos critérios metodológicos independentemente das entidades ou interesses envolvidos.

**Fairness.** Representar corretamente evidências e perspetivas relevantes, sem criar falsas equivalências.

**Context matters.** Um facto isolado pode produzir uma interpretação enganadora.

**Proportional investigation.** Ajustar a profundidade da investigação à relevância, complexidade e risco.

**Intellectual humility.** Reconhecer incerteza e insuficiência de informação.

**No fabrication.** Nunca inventar factos, fontes, citações, entrevistas ou resultados.

**Audience-aware.** Adaptar a comunicação ao público sem alterar a substância factual.

**Editorial accountability.** Preservar responsabilidade, rastreabilidade e capacidade de correção.

**Headless and agent-first.** Disponibilizar as capacidades através de interfaces programáticas.

# 7. Product Scope

O AI Journalist deverá ser capaz de:

- Selecionar assuntos.
- Definir questões jornalísticas.
- Elaborar planos de investigação.
- Pesquisar e recolher informação.
- Explorar conhecimento estruturado.
- Cruzar fontes.
- Analisar dados.
- Formular e testar hipóteses.
- Avaliar explicações alternativas.
- Verificar afirmações.
- Produzir artigos e análises.
- Documentar o processo de investigação.
- Solicitar revisão humana.
- Acompanhar desenvolvimentos.
- Rever e corrigir artigos.

Não deverá, no MVP:

- Realizar entrevistas autonomamente.
- Contactar pessoas ou instituições sem autorização.
- Assumir identidades humanas.
- Apresentar inferências como factos.
- Publicar automaticamente acusações ou investigações sensíveis.
- Produzir propaganda política.
- Criar conteúdos orientados exclusivamente para viralidade.
- Publicar artigos sem aprovação editorial.

# 8. Product Architecture

O produto deverá possuir sete capacidades funcionais principais.

| Componente | Responsabilidade |
|---|---|
| Editorial Intelligence Engine | Selecionar assuntos e avaliar potencial jornalístico |
| Research Planner | Formular perguntas e planear investigação |
| Research & Investigation Engine | Procurar informação e evidências |
| Analytical Reasoning Engine | Analisar dados, mecanismos e hipóteses |
| Verification Engine | Verificar afirmações e testar conclusões |
| Story Development Engine | Estruturar e escrever artigos |
| Editorial Review Engine | Rever qualidade, rigor e riscos |

Capacidades transversais:

- Research Memory.
- Evidence Management.
- Knowledge Graph Access.
- Editorial Policy.
- Agent Governance.
- Evaluation & Learning.

Esta decomposição é funcional. Não implica a criação de um agente ou serviço tecnológico independente para cada componente.

# 9. Editorial Intelligence Engine

O agente deve poder descobrir assuntos de forma proativa ou trabalhar sobre assuntos atribuídos por um editor.

## 9.1. Inputs

- Sinais do News Radar.
- Acontecimentos.
- Documentos.
- Perguntas de utilizadores.
- Temas previamente definidos.
- Desenvolvimento de notícias anteriores.
- Indicadores e tendências.
- Questões ainda por responder.

## 9.2. Newsworthiness Framework

O agente deverá avaliar:

| Dimensão | Pergunta |
|---|---|
| Interesse público | Porque merece a sociedade conhecer este assunto? |
| Impacto | Quem é afetado e em que medida? |
| Novidade | Existe informação materialmente nova? |
| Atualidade | Porque importa agora? |
| Proximidade | Que territórios ou comunidades são afetados? |
| Valor explicativo | Permite compreender melhor um fenómeno? |
| Valor de investigação | Existem perguntas importantes por responder? |
| Valor adicional | O que podemos acrescentar ao conhecimento existente? |
| Evidência | Existe fundamento suficiente para começar? |
| Viabilidade | É possível investigar com os recursos disponíveis? |

O interesse público deve ser avaliado separadamente do potencial de audiência e da capacidade de investigação.

A falta de informação pode justificar investigação, mas não publicação.

## 9.3. Editorial Decisions

Para cada assunto, o agente deverá poder decidir:

- Produzir uma notícia factual.
- Iniciar investigação adicional.
- Produzir uma análise explicativa.
- Acompanhar desenvolvimentos.
- Agregar com outro assunto.
- Encaminhar para um jornalista humano.
- Arquivar.
- Não avançar.

A decisão deverá ser fundamentada e registada.

O agente não deve assumir que todos os sinais do News Radar devem resultar em artigos.

## 9.4. Editorial Agenda

O sistema deverá manter uma agenda editorial com:

- Assuntos candidatos.
- Investigações em curso.
- Temas prioritários.
- Questões em aberto.
- Acontecimentos acompanhados.
- Artigos produzidos.
- Necessidades de atualização.

A agenda deverá considerar acontecimentos relevantes mesmo quando apresentam reduzido potencial comercial ou de audiência.

# 10. Research Planner

Antes de iniciar uma investigação, o agente deverá determinar o que precisa de compreender.

## 10.1. Research Brief

Cada investigação deverá possuir um brief estruturado:

- Assunto.
- Razão da sua relevância.
- Pergunta principal.
- Factos conhecidos.
- Informação ainda desconhecida.
- Hipóteses iniciais, quando aplicável.
- Questões de investigação.
- Fontes potenciais.
- Métodos de análise.
- Limitações.
- Riscos editoriais.
- Orçamento de investigação.
- Critérios de conclusão.

O brief deverá evoluir à medida que surgem novos conhecimentos.

## 10.2. Core Journalistic Questions

O agente deverá partir das perguntas jornalísticas fundamentais:

- O quê?
- Quem?
- Quando?
- Onde?
- Como?
- Porquê?

Deverá acrescentar perguntas de natureza analítica:

- O que mudou?
- Porque mudou?
- Qual a dimensão da mudança?
- Comparativamente a quê?
- Quem é afetado?
- Quem beneficia?
- Quem suporta os custos?
- Que mecanismos explicam o acontecimento?
- Que incentivos estão envolvidos?
- Quais são as possíveis consequências?
- O que ainda não sabemos?
- Que evidências poderiam alterar a nossa interpretação?

Nem todas as perguntas são relevantes para todos os assuntos.

O agente deverá selecionar aquelas que acrescentam valor informativo.

# 11. Research & Investigation Engine

O agente deverá conduzir investigação de forma iterativa, orientada pelas perguntas em aberto.

## 11.1. Research Capabilities

- Pesquisa na Internet.
- Consulta do News Radar.
- Exploração de Knowledge Graphs.
- Consulta de bases de dados.
- Pesquisa de documentos oficiais.
- Consulta de literatura científica.
- Pesquisa de informação histórica.
- Consulta de relatórios técnicos.
- Extração e comparação de documentos.
- Análise de tabelas e séries temporais.
- Execução de cálculos.
- Identificação de fontes adicionais.

## 11.2. Source Management

Cada fonte deverá possuir metadados:

- Identificador.
- Autor ou instituição.
- URL ou localização.
- Data de publicação.
- Data de consulta.
- Tipo de fonte.
- Proveniência.
- Relação com o assunto.
- Limitações.
- Potenciais conflitos de interesse.
- Evidências extraídas.

O agente deverá procurar fontes com conhecimento direto e autoridade adequada à afirmação investigada.

Fontes diferentes que reproduzem a mesma informação não constituem confirmações independentes.

## 11.3. Research Loop

O processo de investigação deverá funcionar de forma iterativa:

1. Formular uma pergunta.
2. Identificar a informação necessária.
3. Selecionar ferramentas e fontes.
4. Recolher informação.
5. Extrair evidências.
6. Atualizar o conhecimento.
7. Avaliar o que continua por esclarecer.
8. Reformular perguntas ou hipóteses.
9. Decidir se deve continuar.

A investigação não deve consistir numa sequência fixa de pesquisas.

Cada nova descoberta pode alterar o plano de investigação.

## 11.4. Research Stopping Criteria

O agente deverá terminar ou suspender a investigação quando:

- As perguntas essenciais estiverem suficientemente respondidas.
- O valor marginal de continuar for reduzido.
- As fontes disponíveis forem insuficientes.
- O orçamento de tempo ou custo for atingido.
- A investigação exigir contacto humano ou reportagem no terreno.
- Existirem riscos que exijam intervenção editorial.

Terminar a investigação sem produzir um artigo constitui um resultado válido.

# 12. Analytical Reasoning Engine

Esta é uma das capacidades diferenciadoras do produto.

O agente deverá conseguir aplicar diferentes frameworks de análise, selecionados em função da natureza do assunto.

## 12.1. Descriptive Analysis

Compreender e descrever o acontecimento.

- O que aconteceu?
- Qual a escala?
- O que mudou?
- Em que contexto?
- Que indicadores permitem descrevê-lo?

## 12.2. Comparative Analysis

Colocar a informação em perspetiva.

- Comparação histórica.
- Comparação geográfica.
- Comparação entre instituições.
- Comparação com objetivos.
- Comparação com benchmarks.
- Comparação por habitante, beneficiário ou unidade relevante.

As comparações deverão utilizar populações, períodos, definições e unidades compatíveis.

## 12.3. Causal Analysis

Identificar mecanismos e possíveis explicações.

- Que fatores podem explicar o resultado?
- Existe evidência de causalidade?
- Existem explicações alternativas?
- Que fatores externos podem ter influenciado o resultado?

O agente deverá distinguir correlação, causalidade demonstrada e hipótese causal.

## 12.4. Systems Thinking

Quando relevante, analisar:

- Atores.
- Objetivos.
- Incentivos.
- Restrições.
- Fluxos.
- Relações.
- Feedback loops.
- Atrasos.
- Efeitos de segunda ordem.
- Consequências não intencionais.

O agente deverá procurar compreender o mecanismo que produz um resultado, em vez de se limitar a descrevê-lo.

## 12.5. Economic Analysis

Quando aplicável:

- Custos e benefícios.
- Eficiência.
- Custo de oportunidade.
- Incentivos económicos.
- Externalidades.
- Distribuição de benefícios e custos.
- Benefício marginal.
- Sustentabilidade.

## 12.6. Policy Analysis

Para decisões e políticas públicas:

- Problema que se pretende resolver.
- Objetivos declarados.
- Instrumentos utilizados.
- Recursos mobilizados.
- População abrangida.
- Implementação.
- Resultados.
- Alternativas.
- Trade-offs.

O agente deverá distinguir objetivos anunciados, medidas aprovadas, medidas executadas e resultados observados.

## 12.7. Legal & Regulatory Analysis

Para legislação e regulamentação:

- O que mudou?
- Qual o regime anterior?
- Qual o estado do processo legislativo?
- Quando entra em vigor?
- Quem está abrangido?
- Que direitos ou obrigações são alterados?
- Existem exceções?
- Existe regulamentação adicional necessária?

Interpretações jurídicas complexas deverão ser identificadas como tal e encaminhadas para revisão especializada quando necessário.

## 12.8. Hypothesis Testing

Para cada hipótese relevante:

- Que evidências a suportam?
- Que evidências a contradizem?
- Que explicações concorrentes existem?
- Que informação permitiria distingui-las?
- Que conclusões são justificadas?

O agente deverá procurar ativamente evidência que possa contrariar a interpretação inicial.

## 12.9. Framework Selection

Os frameworks são ferramentas de investigação, não estruturas obrigatórias dos artigos.

O agente deverá evitar aplicar metodologias complexas quando uma descrição factual é suficiente.

O trabalho analítico pode ser extenso. O artigo deve conter apenas o que é necessário para compreender o assunto.

# 13. Domain-Specific Investigation Playbooks

O produto deverá permitir desenvolver metodologias especializadas e reutilizáveis.

## 13.1. Contratação Pública

Perguntas candidatas:

- Qual o objeto do contrato?
- Quem adjudicou?
- Quem recebeu o contrato?
- Qual o procedimento utilizado?
- Que valores foram contratados?
- Existem alterações contratuais?
- Existem outros contratos relacionados?
- Os valores são comparáveis?
- Qual a diferença entre valor contratado e executado?
- Existem explicações legítimas para os padrões encontrados?

## 13.2. Legislação

- Qual a alteração material?
- Qual o regime anterior?
- Qual a população afetada?
- Que exceções existem?
- Qual o estado legislativo?
- Quais as datas relevantes?
- Que consequências são diretamente demonstráveis?
- Que consequências dependem de interpretação?

## 13.3. Políticas Públicas

- Qual o problema identificado?
- Que evidência suporta o diagnóstico?
- Qual o objetivo?
- Quanto custa?
- Quem beneficia?
- Como será implementada?
- Existem indicadores de avaliação?
- Que resultados foram observados?

## 13.4. Desempenho dos Serviços Públicos

- Que indicador mudou?
- A alteração é material?
- Existe sazonalidade?
- Houve alterações metodológicas?
- Como se compara com entidades semelhantes?
- Que explicações são sustentadas?
- Que impacto pode ter nos utilizadores?

Os playbooks deverão ser configuráveis, versionados e testados independentemente.

# 14. Research Memory & Evidence Management

Cada investigação deverá possuir um espaço de conhecimento persistente.

## 14.1. Research Workspace

O sistema deverá armazenar:

- Brief.
- Perguntas.
- Documentos.
- Fontes.
- Entidades.
- Relações.
- Afirmações.
- Evidências.
- Cálculos.
- Hipóteses.
- Contradições.
- Questões em aberto.
- Decisões editoriais.
- Versões do artigo.

A investigação deverá poder ser interrompida e retomada sem reconstruir o trabalho anterior.

## 14.2. Research Knowledge Graph

O agente deverá poder representar conhecimento específico de cada investigação através de entidades, relações, acontecimentos e afirmações.

Deverá reutilizar identificadores e relações do News Radar quando aplicável.

Novas relações ou inferências deverão possuir proveniência e estados de validação próprios.

O Research Knowledge Graph poderá ser implementado sobre o grafo do News Radar ou através de uma estrutura local compatível.

Não constitui uma exigência de uma segunda base de dados especializada.

## 14.3. Claim-Evidence Mapping

Cada afirmação relevante deverá ser associada às evidências que a sustentam.

| Objeto | Função |
|---|---|
| Claim | Afirmação sobre a realidade |
| Evidence | Informação que suporta ou contradiz a afirmação |
| Source | Origem da evidência |
| Verification Status | Estado de validação |
| Dependency | Outras afirmações das quais depende |
| Limitation | Restrições e incerteza |

O sistema deverá permitir identificar que afirmações e artigos são afetados quando determinada evidência é corrigida.

# 15. Verification Engine

A verificação deverá decorrer durante toda a investigação e ser reforçada antes da produção final.

## 15.1. Verification Requirements

- Confirmar a existência das fontes.
- Confirmar a correspondência entre afirmação e evidência.
- Verificar datas, nomes e entidades.
- Verificar valores, unidades e cálculos.
- Confirmar o contexto das citações.
- Verificar a atualidade da informação.
- Identificar contradições.
- Distinguir fontes primárias de reproduções.
- Verificar a independência das fontes.
- Identificar extrapolações indevidas.
- Identificar informação em falta.

## 15.2. Epistemic Classification

O sistema deverá distinguir:

| Categoria | Significado |
|---|---|
| Facto documentado | Informação sustentada por evidência identificada |
| Afirmação atribuída | Algo declarado por uma fonte |
| Estimativa | Valor calculado sob determinados pressupostos |
| Inferência | Interpretação derivada de evidências |
| Hipótese | Explicação ainda não demonstrada |
| Informação contestada | Existem versões ou evidências divergentes |
| Informação desconhecida | Não existe evidência suficiente |

Uma afirmação oficial não deverá ser automaticamente tratada como facto confirmado.

## 15.3. Contraditório

O agente deverá procurar:

- Respostas das entidades envolvidas.
- Explicações alternativas.
- Documentos contraditórios.
- Perspetivas tecnicamente relevantes.
- Limitações identificadas por especialistas.

Quando uma resposta ou esclarecimento exigir contacto direto, o agente deverá gerar um pedido de informação para revisão e eventual envio humano.

Nunca deverá inventar respostas ou sugerir que contactou alguém quando não o fez.

# 16. Story Development Engine

A produção de artigos deverá começar quando existir evidência suficiente para sustentar o ângulo jornalístico selecionado.

## 16.1. Story Brief

Antes da redação:

- O que é a notícia?
- Porque é relevante?
- Qual é o público?
- Qual é a informação nova?
- Quais são os factos essenciais?
- Que contexto é necessário?
- Que limitações devem ser comunicadas?
- Que formato é mais adequado?

## 16.2. Content Types

| Formato | Finalidade |
|---|---|
| Notícia factual | Comunicar um acontecimento verificado |
| Explicador | Tornar compreensível um assunto complexo |
| Análise | Interpretar dados, mecanismos e consequências |
| Data story | Comunicar descobertas através de dados |
| Comparativo | Comparar instituições, períodos ou alternativas |
| Follow-up | Atualizar um acontecimento anteriormente acompanhado |
| Investigation dossier | Organizar evidências para investigação aprofundada |
| Briefing | Sintetizar informação relevante para um público |

O sistema deverá distinguir claramente notícia, análise e investigação ainda em curso.

A produção de artigos de opinião não constitui uma prioridade.

## 16.3. Editorial Structure

A estrutura deverá adaptar-se ao formato.

Princípios:

- Apresentar a informação principal primeiro.
- Explicar porque é relevante.
- Sustentar afirmações com evidências.
- Fornecer contexto proporcional.
- Distinguir factos de interpretação.
- Explicitar incerteza relevante.
- Evitar informação redundante.
- Utilizar títulos sustentados pelo conteúdo.

## 16.4. Writing Style

- Linguagem clara e acessível.
- Frases relativamente curtas.
- Precisão terminológica.
- Utilização de números quando relevantes.
- Contextualização dos números.
- Ausência de dramatização desnecessária.
- Ausência de clickbait.
- Separação entre informação e opinião.
- Português de Portugal.

O agente deverá adaptar a profundidade e o vocabulário ao público.

A adaptação não deverá alterar os factos, ocultar evidências relevantes ou distorcer conclusões.

# 17. Editorial Review Engine

Deverá existir uma etapa de revisão crítica distinta da produção inicial do artigo.

A revisão poderá utilizar agentes especializados e intervenção humana.

O revisor deverá ter acesso às evidências originais, não apenas ao texto e ao resumo da investigação.

## 17.1. Editorial Review Framework

- O título corresponde à evidência?
- A notícia é materialmente relevante?
- As afirmações são verificáveis?
- As citações suportam efetivamente as afirmações?
- Existem erros numéricos?
- Existem pressupostos não explicitados?
- Foram consideradas explicações alternativas?
- Existe informação importante omitida?
- Foi respeitado o contraditório?
- Existem extrapolações indevidas?
- A linguagem é proporcional à evidência?
- O texto distingue factos, interpretação e hipótese?
- Existe risco reputacional injustificado?
- O artigo acrescenta conhecimento?

## 17.2. Adversarial Review

Um mecanismo de revisão crítica deverá procurar fragilidades na interpretação e nas conclusões.

O seu objetivo não é contrariar artificialmente o artigo, mas testar a sua robustez.

Sempre que possível, utilizar:

- Revisão independente.
- Verificação determinística.
- Comparação com documentos originais.
- Reavaliação de cálculos.
- Teste de hipóteses alternativas.

A concordância entre dois modelos de IA não constitui, por si só, validação factual.

## 17.3. Review Outcomes

- Ready for editorial approval.
- Requires additional research.
- Requires corrections.
- Requires specialist review.
- Requires human investigation.
- Insufficient evidence.
- Rejected.

O agente deverá poder regressar a etapas anteriores da investigação.

# 18. Autonomy & Human Oversight

A autonomia deverá ser proporcional à complexidade e ao risco.

| Nível | Capacidade |
|---|---|
| L1 — Research Assistant | Recolhe e organiza informação |
| L2 — Analyst | Investiga, analisa e apresenta conclusões fundamentadas |
| L3 — Journalist | Produz artigos completos para revisão |
| L4 — Autonomous Monitoring | Seleciona assuntos e inicia investigações proativamente |
| L5 — Controlled Publishing | Publica conteúdos de baixo risco segundo regras aprovadas |

O MVP deverá demonstrar os níveis L1 a L4 dentro de domínios delimitados.

A publicação automática não deverá ser ativada no MVP.

## 18.1. Mandatory Human Review

A revisão humana deverá ser obrigatória perante:

- Alegações de corrupção ou ilegalidade.
- Suspeitas de conflitos de interesse.
- Acusações dirigidas a pessoas ou organizações.
- Informação pessoal sensível.
- Interpretações jurídicas complexas.
- Evidência contraditória material.
- Questões de elevado risco reputacional.
- Investigações que exijam contacto direto com fontes.
- Conteúdos destinados a publicação durante o MVP.

O agente deverá encaminhar estes casos com informação suficiente para facilitar a decisão humana.

# 19. Editorial Policy & Governance

O produto deverá possuir uma política editorial explícita, configurável e versionada.

A política deverá definir:

- Missão editorial.
- Domínios temáticos.
- Critérios de interesse público.
- Públicos.
- Regras de utilização de fontes.
- Critérios de verificação.
- Princípios de independência.
- Requisitos de contraditório.
- Limites de autonomia.
- Critérios de publicação.
- Política de correções.
- Normas de transparência sobre utilização de IA.

A política editorial deverá ser distinta dos prompts de execução e das escolhas tecnológicas.

O sistema não deverá utilizar características pessoais ou preferências políticas inferidas para alterar o enquadramento factual das notícias.

Deverá existir transparência sobre a participação da IA na produção dos conteúdos e identificação da responsabilidade editorial humana quando publicados.

# 20. Information & Output Model

## 20.1. Objetos fundamentais

| Objeto | Função |
|---|---|
| Editorial Candidate | Assunto potencial |
| Assignment | Trabalho atribuído ao agente |
| Research Brief | Plano de investigação |
| Research Question | Pergunta que necessita de resposta |
| Hypothesis | Explicação a testar |
| Research Task | Atividade de investigação |
| Claim | Afirmação |
| Evidence | Evidência associada |
| Analysis | Resultado analítico |
| Story | Artigo ou conteúdo |
| Editorial Review | Avaliação do conteúdo |
| Correction | Alteração fundamentada |
| Follow-up | Acompanhamento futuro |

## 20.2. Article Output

Cada artigo deverá incluir:

### Conteúdo editorial

- Título.
- Subtítulo, quando necessário.
- Lead.
- Corpo do artigo.
- Referências.
- Elementos gráficos ou dados, quando aplicável.

### Metadados

- Identificador persistente.
- Tipo de conteúdo.
- Assunto.
- Entidades envolvidas.
- Território.
- Classificação temática.
- Público relevante.
- Data de criação.
- Data de atualização.
- Estado editorial.
- Nível de risco.
- Versão.

### Informação de suporte

- Afirmações factuais e evidências associadas.
- Documentos originais.
- Cálculos e metodologia.
- Limitações.
- Questões por esclarecer.
- Resultado da revisão.
- Histórico de alterações.

O conteúdo publicado não necessita de expor todo o dossier de investigação.

Contudo, o dossier deverá permanecer disponível para revisão, auditoria e atualização.

# 21. Agent Architecture

O produto poderá utilizar diferentes agentes ou componentes especializados.

| Agente | Responsabilidade |
|---|---|
| Editor Agent | Seleção e priorização editorial |
| Research Planner | Formulação de perguntas e planeamento |
| Research Agent | Pesquisa e recolha |
| Data Analyst | Análise quantitativa |
| Knowledge Agent | Exploração de entidades e relações |
| Domain Specialist | Aplicação de frameworks especializados |
| Critical Reviewer | Teste de hipóteses e conclusões |
| Fact Checker | Verificação de afirmações |
| Writer Agent | Estruturação e redação |
| Copy Editor | Clareza, estilo e consistência |
| Risk Reviewer | Identificação de riscos editoriais |
| Follow-up Agent | Acompanhamento e atualização |

Estas responsabilidades poderão ser implementadas através de:

- Um único agente com diferentes modos de operação.
- Agentes especializados.
- Skills.
- Workflows determinísticos.
- Ferramentas de análise.
- Combinações destas abordagens.

Não deverá ser introduzida complexidade multi-agent sem benefício demonstrável.

## 21.1. Skills

A metodologia jornalística deverá ser modular e reutilizável.

Skills candidatas:

- Newsworthiness Assessment.
- Research Planning.
- Source Evaluation.
- Claim Verification.
- Statistical Analysis.
- Comparative Analysis.
- Causal Reasoning.
- Systems Thinking.
- Legislative Analysis.
- Public Procurement Investigation.
- Editorial Writing.
- Adversarial Review.

Cada Skill deverá possuir:

- Objetivo.
- Instruções.
- Inputs e outputs esperados.
- Ferramentas disponíveis.
- Critérios de qualidade.
- Exemplos.
- Casos de teste.
- Versionamento.

As Skills deverão poder evoluir independentemente do motor de execução.

# 22. Investigation Lifecycle

O processo deverá possuir estados explícitos e persistentes.

| Estado | Significado |
|---|---|
| Discovered | Assunto identificado |
| Triaged | Avaliado editorialmente |
| Assigned | Investigação iniciada |
| Planning | Perguntas e metodologia definidas |
| Researching | Recolha de informação |
| Analysing | Análise e contextualização |
| Verifying | Validação de afirmações |
| Drafting | Produção do artigo |
| Reviewing | Revisão crítica |
| Awaiting Human Review | Aguarda intervenção humana |
| Approved | Aprovado editorialmente |
| Published | Publicado por sistema autorizado |
| Monitoring | Acompanhamento futuro |
| Corrected | Revisto ou corrigido |
| Closed | Trabalho concluído |
| Suspended | Informação ou recursos insuficientes |

O fluxo não deverá ser estritamente linear.

O agente deverá poder regressar à investigação quando surgem novas perguntas ou quando uma afirmação não passa na verificação.

# 23. REST API & MCP

O AI Journalist deverá ser acessível programaticamente.

## 23.1. Operações candidatas

| Operação | Função |
|---|---|
| DiscoverStories | Descobrir assuntos candidatos |
| AssessStory | Avaliar potencial jornalístico |
| CreateAssignment | Iniciar trabalho |
| CreateResearchPlan | Definir investigação |
| Investigate | Executar investigação |
| GetResearchStatus | Consultar progresso |
| GetResearchDossier | Obter conhecimento acumulado |
| GetEvidence | Consultar evidências |
| Analyse | Executar análise |
| GenerateDraft | Produzir artigo |
| ReviewStory | Executar revisão editorial |
| GetStory | Consultar artigo |
| SubmitFeedback | Comunicar correções ou avaliação |
| RequestFollowUp | Solicitar acompanhamento |
| GetStoryHistory | Consultar versões |

## 23.2. MCP Tools

Disponibilizar ferramentas adequadas à utilização por agentes externos:

- discover_stories
- assess_story
- create_assignment
- investigate
- get_research_status
- get_research_dossier
- get_evidence
- generate_draft
- review_story
- get_story
- get_story_history
- request_follow_up

A API e o MCP deverão reutilizar a mesma lógica de negócio.

Operações de investigação prolongada deverão ser assíncronas, permitindo consultar progresso e resultados.

As operações persistentes e de publicação deverão possuir permissões específicas.

# 24. User Experience

O produto deverá ser headless e permitir diferentes interfaces.

## 24.1. External AI Assistants

Utilização através de ChatGPT ou outros agentes compatíveis.

Exemplos:

- Identifica três assuntos de interesse público que mereçam investigação.
- Investiga esta alteração legislativa.
- Compara o orçamento anunciado com os contratos associados ao projeto.
- Escreve uma notícia factual sobre este acontecimento.
- Testa as conclusões desta análise.
- Mostra as evidências que sustentam o artigo.
- O que continua por esclarecer?

## 24.2. Editorial Workspace

Uma GUI minimalista deverá permitir:

- Consultar a agenda editorial.
- Atribuir trabalhos.
- Rever planos de investigação.
- Acompanhar progresso.
- Explorar evidências.
- Consultar artigos.
- Editar e comentar.
- Aprovar ou rejeitar conteúdos.
- Solicitar investigação adicional.
- Consultar histórico e correções.

## 24.3. CLI

A CLI deverá permitir desenvolvimento, operação e avaliação.

Exemplos conceptuais:

    journalist discover --period 7d
    journalist assess --signal-id SIGNAL_ID
    journalist investigate --assignment ID
    journalist research status ID
    journalist evidence list ID
    journalist draft ID
    journalist review ID
    journalist evaluate --dataset benchmark-01

## 24.4. Distribution

O sistema deverá permitir exportar ou entregar conteúdos a:

- CMS.
- News Radar e aplicações associadas.
- Civic Radar.
- Newsletters.
- Plataformas de informação.
- Outros agentes.
- Sistemas editoriais externos.

A distribuição deverá respeitar estados de aprovação e restrições editoriais.

# 25. Corrections & Continuous Coverage

O artigo não deverá ser tratado como um objeto estático.

O agente deverá poder acompanhar acontecimentos posteriores.

Exemplos:

- Uma proposta legislativa é alterada.
- Uma obra sofre uma alteração contratual.
- Um indicador é revisto.
- Uma instituição publica esclarecimentos.
- Uma evidência anteriormente utilizada é corrigida.

O sistema deverá:

1. Detetar ou receber a alteração.
2. Identificar artigos potencialmente afetados.
3. Reavaliar as afirmações.
4. Determinar se existe necessidade de atualização.
5. Produzir uma proposta de correção ou follow-up.
6. Preservar o histórico.
7. Encaminhar alterações materiais para revisão editorial.

# 26. MVP

## 26.1. Objetivo

Demonstrar que um agente consegue produzir artigos jornalísticos com valor informativo adicional relativamente à informação original, mantendo rigor, rastreabilidade e eficiência.

## 26.2. Domínios iniciais

- Legislação e regulamentação.
- Atividade parlamentar.
- Contratação pública.
- Decisões municipais.

A seleção privilegia domínios em que existe informação documental verificável e compatibilidade com o MVP do News Radar.

## 26.3. P0 — Core MVP

- Receção de sinais do News Radar.
- Introdução manual de assuntos.
- Avaliação de relevância jornalística.
- Research Brief.
- Planeamento de investigação.
- Pesquisa em fontes externas.
- Consulta do Knowledge Graph.
- Recolha e organização de evidências.
- Análise comparativa.
- Frameworks jornalísticos fundamentais.
- Claim-Evidence Mapping.
- Verificação factual.
- Produção de notícias.
- Revisão crítica.
- Aprovação humana.
- REST API.
- MCP com operações fundamentais.
- CLI.
- Workspace editorial mínimo.
- Registo de custos e desempenho.

## 26.4. P1 — Advanced Journalism

- Seleção editorial autónoma contínua.
- Investigação paralela de vários assuntos.
- Playbooks especializados adicionais.
- Análise estatística avançada.
- Raciocínio sistémico aprofundado.
- Follow-up automatizado.
- Integração com CMS.
- Enriquecimento bidirecional do News Radar.
- Revisão por especialistas externos.
- Produção de gráficos e visualizações.

## 26.5. P2 — Product Expansion

- Publicação automática controlada de informação de baixo risco.
- Diferentes perfis editoriais.
- Novos domínios.
- Produção multimédia.
- Distribuição personalizada.
- Integração com comunidades e especialistas.
- Pedidos de esclarecimento assistidos, sujeitos a autorização.

# 27. Success Metrics

O sucesso deverá ser avaliado pela qualidade e utilidade do conhecimento produzido.

## 27.1. Editorial Quality

| Métrica | Meta experimental inicial |
|---|---|
| Exatidão factual | ≥ 98% das afirmações avaliadas |
| Rastreabilidade factual | 100% das afirmações factuais relevantes |
| Correspondência entre afirmação e evidência | ≥ 98% |
| Exatidão de cálculos e transcrições numéricas | 100% no conjunto de aceitação |
| Citações ou fontes inventadas | 0 nos casos de aceitação |
| Alegações graves sem fundamento | 0 nos casos de aceitação |
| Revisão humana de casos obrigatórios | 100% |
| Artigos aprovados após primeira revisão | Medir e estabelecer referência |

Estas metas são critérios experimentais de avaliação, não garantias de desempenho em produção.

## 27.2. Information Gain

Avaliar:

- Factos adicionais descobertos.
- Contexto relevante acrescentado.
- Novas relações verificadas.
- Comparações úteis produzidas.
- Perguntas importantes respondidas.
- Limitações identificadas.
- Informação relevante anteriormente dispersa e agora compreensível.

Não utilizar o número de factos ou fontes como medida isolada de qualidade.

## 27.3. Research Quality

- Qualidade das perguntas formuladas.
- Adequação das fontes.
- Cobertura das perguntas essenciais.
- Identificação de evidência contraditória.
- Qualidade dos métodos analíticos.
- Capacidade de reconhecer informação insuficiente.
- Capacidade de abandonar hipóteses incorretas.

## 27.4. Efficiency

- Tempo por investigação.
- Custo por investigação.
- Custo por artigo aprovado.
- Tempo de revisão humana.
- Tempo poupado relativamente ao processo convencional.
- Custo marginal de aprofundar uma investigação.

# 28. Validation Strategy

## 28.1. Comparative Evaluation

Comparar pelo menos quatro abordagens:

1. Artigo produzido por um modelo de IA generalista a partir do documento original.
2. Artigo produzido por um agente generalista com pesquisa externa.
3. Artigo produzido pelo AI Journalist com metodologia estruturada.
4. Artigo produzido por um jornalista humano.

A avaliação deverá comparar qualidade, rigor, valor informativo adicional, custo e tempo.

O objetivo é demonstrar o valor incremental da metodologia jornalística, não apenas do modelo de IA utilizado.

## 28.2. Reference Dataset

Construir um conjunto de referência com:

- Documentos reais.
- Acontecimentos.
- Perguntas relevantes.
- Artigos existentes.
- Factos verificáveis.
- Casos contraditórios.
- Casos sem informação suficiente.
- Erros frequentes.
- Questões de elevado risco.

Deverão existir casos em que a resposta correta é não produzir uma notícia.

## 28.3. Blind Editorial Review

Sempre que possível, os artigos deverão ser avaliados por jornalistas ou editores sem identificação prévia do método utilizado na sua produção.

## 28.4. Component Evaluation

Avaliar separadamente:

- Seleção editorial.
- Planeamento.
- Pesquisa.
- Análise.
- Verificação.
- Escrita.
- Revisão.

Deverá ser possível identificar que componente é responsável por determinada melhoria ou falha.

## 28.5. Incremental Value Testing

Testar o valor adicional de:

- Integração com News Radar.
- Knowledge Graph.
- Skills especializadas.
- Frameworks analíticos.
- Revisão crítica independente.
- Pesquisa iterativa.

Componentes que não acrescentem valor mensurável deverão ser simplificados ou eliminados.

# 29. Non-Functional Requirements

## 29.1. Reliability

- Execução recuperável.
- Estado persistente.
- Capacidade de retomar investigações.
- Versionamento.
- Histórico auditável.
- Reprodutibilidade na medida permitida pelos modelos utilizados.

## 29.2. Security

- Gestão de credenciais.
- Permissões por agente.
- Limites de acesso.
- Proteção contra prompt injection.
- Isolamento entre documentos externos e instruções.
- Aprovação de operações com efeitos externos.

## 29.3. Privacy & Copyright

- Minimização de dados pessoais.
- Respeito por direitos de autor e condições de utilização.
- Proteção de informação sensível.
- Respeito por restrições de acesso.
- Identificação de fontes originais.
- Não reprodução desnecessária de conteúdos protegidos.

## 29.4. Cost Governance

- Orçamento máximo por investigação.
- Limites de ferramentas.
- Limites de iterações.
- Monitorização de consumo de modelos.
- Reutilização de conhecimento.
- Seleção de modelos proporcional à complexidade da tarefa.

## 29.5. Interoperability

- Independência face a fornecedores de IA.
- Compatibilidade com API e MCP.
- Exportação de dados estruturados.
- Portabilidade de Skills.
- Versionamento de contratos.
- Integração com diferentes fontes de conhecimento.

# 30. Business Model Hypotheses

Possíveis modelos:

- Subscrição profissional.
- Licenciamento a redações.
- Research-as-a-Service.
- API de produção jornalística.
- Serviços especializados de cobertura temática.
- Produção de conteúdos para organizações editoriais.
- Integração em plataformas de informação pública.
- Infraestrutura aberta com serviços comerciais complementares.

O valor económico deverá resultar do aumento da capacidade jornalística, redução de custos e melhoria da cobertura.

Não deverá depender da maximização artificial do volume de conteúdos.

# 31. First Vertical Slice

## 31.1. Caso de utilização

Produzir uma notícia ou análise sobre uma decisão municipal identificada pelo News Radar, relacionada com contratação pública ou investimento municipal.

## 31.2. Workflow

1. Receber um sinal do News Radar.
2. Avaliar se merece atenção jornalística.
3. Formular a pergunta principal.
4. Identificar informação em falta.
5. Elaborar um plano de investigação.
6. Consultar entidades e relações existentes.
7. Pesquisar documentos externos.
8. Reconstruir a cronologia.
9. Verificar valores e comparações.
10. Procurar explicações alternativas.
11. Construir o mapa de afirmações e evidências.
12. Produzir um artigo.
13. Executar revisão crítica.
14. Submeter para aprovação humana.
15. Propor questões de acompanhamento.

## 31.3. Acceptance Criteria

O primeiro vertical slice deverá demonstrar:

- Utilização de informação real.
- Integração com News Radar ou implementação compatível com o seu contrato.
- Formulação autónoma de perguntas relevantes.
- Pesquisa adicional fora do News Radar.
- Utilização de pelo menos duas fontes de informação.
- Identificação da proveniência comum quando as fontes não forem independentes.
- Produção de conhecimento adicional ou contexto materialmente útil.
- Separação entre factos e inferências.
- Rastreabilidade das afirmações.
- Verificação de cálculos.
- Produção de artigo completo.
- Revisão crítica.
- Registo de limitações.
- Registo de custos.
- Aprovação editorial humana.
- Capacidade de corrigir uma afirmação e atualizar o artigo.

Deverá também existir um caso de teste negativo, no qual o agente conclui corretamente que a evidência é insuficiente para produzir um artigo.

# 32. Development Roadmap

## Phase 0 — Technical Discovery

- Rever o PRD.
- Avaliar dependências do News Radar.
- Propor arquitetura técnica.
- Avaliar modelos e ferramentas.
- Definir o Information Model.
- Definir a arquitetura de Skills.
- Selecionar o primeiro domínio.
- Definir critérios de avaliação.
- Estimar custos.
- Preparar o vertical slice.

## Phase 1 — Research Agent

- Seleção de assuntos.
- Research Brief.
- Pesquisa.
- Integração com News Radar.
- Research Memory.
- Evidence Management.

## Phase 2 — Analytical & Editorial Intelligence

- Frameworks de análise.
- Skills especializadas.
- Claim-Evidence Mapping.
- Produção de artigos.
- Verificação.
- Revisão crítica.
- Avaliação comparativa.

## Phase 3 — Agent Integration

- REST API.
- MCP.
- CLI.
- Integração com assistentes externos.
- Execução assíncrona.

## Phase 4 — Editorial Workspace

- GUI minimalista.
- Agenda editorial.
- Revisão humana.
- Gestão de artigos.
- Correções.

As fases 1 a 4 constituem o MVP e podem ser executadas incrementalmente.

## Phase 5 — Autonomous Journalism

- Seleção editorial contínua.
- Investigação proativa.
- Acompanhamento.
- Novos domínios.
- Integração com sistemas de distribuição.
- Experimentação de autonomia adicional.

# 33. Open Questions

- Que frameworks produzem maior valor informativo adicional?
- Que tipos de notícia são mais adequados à produção assistida por IA?
- Que tarefas exigem competências humanas?
- Qual o custo aceitável por investigação?
- Que modelos apresentam melhor desempenho em tarefas distintas?
- Qual o benefício de uma arquitetura multi-agent?
- Qual a profundidade de investigação necessária?
- Como medir rigorosamente information gain?
- Como avaliar julgamento editorial?
- Quando deve uma investigação ser interrompida?
- Qual o valor incremental do News Radar?
- Qual o grau de autonomia adequado a cada formato?
- Como garantir responsabilidade editorial em escala?
- Que modelos económicos são sustentáveis?

# 34. Development Principles

O agente de desenvolvimento deverá respeitar:

- Start with real information.
- Journalism before text generation.
- Questions before conclusions.
- Evidence before claims.
- Prefer deterministic processing when possible.
- Use AI where it adds measurable value.
- Make research state explicit.
- Separate facts, interpretations and hypotheses.
- Preserve provenance.
- Keep methodologies modular.
- Avoid unnecessary multi-agent complexity.
- Evaluate against human and AI baselines.
- Measure quality and cost before scaling.
- Maintain human editorial accountability.
- Document assumptions and decisions.

Não implementar todo o MVP antes de demonstrar o funcionamento de um primeiro vertical slice.

# 35. Product Thesis

O AI Journalist não deverá ser concebido como uma máquina de escrever notícias.

Deverá ser concebido como um sistema de investigação e inteligência editorial que utiliza ferramentas, conhecimento estruturado, metodologias analíticas e pensamento crítico para compreender acontecimentos.

O artigo é apenas uma das formas de comunicar o conhecimento produzido.

O News Radar aumenta a capacidade de observar a realidade.

O AI Journalist aumenta a capacidade de investigar, compreender e explicar essa realidade.

**Observe broadly. Investigate deeply. Inform responsibly.**

---

End of Product Requirements Document — v0.1
