# AgroBoard

Painel web de gestão para produtores rurais: safras, custos, armazém, crédito rural e preços de grãos em um só lugar.

> **Versão vitrine (portfólio).** Esta é uma versão pública e reduzida de um protótipo em desenvolvimento. Todos os dados exibidos são **fictícios** e as integrações externas foram omitidas (veja [Status](#status)).

## O problema

Muitos produtores controlam custos, estoque de grãos e financiamentos em cadernos, planilhas soltas e notas de papel. Isso dificulta saber, durante a safra, quanto já foi gasto, qual a margem esperada e quando vencem as parcelas do crédito.

O AgroBoard reúne essas informações em um painel, organizado por propriedade e por safra.

## Status

**Protótipo em desenvolvimento.** Esta versão pública serve para demonstrar a interface e a arquitetura.

**O que funciona nesta versão** (testado: 15 testes automatizados e execução local):

- Login com sessão, proteção CSRF e limite de tentativas
- Cadastro de propriedades e safras (talhões, área, meta de produtividade)
- Custos de produção por categoria, com resumo por safra, DRE e relatório em PDF
- Armazém: entradas e saídas de grãos, com saldo em estoque
- Crédito rural: catálogo de linhas, simulação, financiamentos ativos e parcelas
- Registro de aplicações por talhão (produto, dose, carência)
- Cotações de grãos e alertas de preço (os alertas são gravados, mas **nenhuma notificação é enviada**)
- Dados de demonstração criados automaticamente na primeira execução

**O que NÃO existe nesta versão pública:**

- Pagamento e assinaturas
- Mensageria e envio de e-mail
- Recebimento automático de documentos (a aba *Documentos* fica vazia)
- Cadastro de novos usuários e recuperação de senha (só o usuário demo)
- Gestão de equipe

Nada foi testado em produção com usuários reais.

## Prints

> Os arquivos abaixo ainda precisam ser adicionados (veja a seção "Como gerar os prints" nas instruções entregues junto com o projeto).

| Tela | Print |
|---|---|
| Login | ![Login](docs/screenshots/01-login.png) |
| Visão geral | ![Visão geral](docs/screenshots/02-dashboard.png) |
| Custos e DRE da safra | ![Custos](docs/screenshots/03-custos.png) |
| Armazém | ![Armazém](docs/screenshots/04-armazem.png) |
| Crédito rural | ![Crédito](docs/screenshots/05-credito.png) |

## Tecnologias

- **Backend:** Python, FastAPI, Uvicorn
- **Banco de dados:** SQLite
- **Frontend:** templates Jinja2, Alpine.js, Tailwind CSS (CDN), Chart.js
- **Outros:** APScheduler, httpx, PyMuPDF (PDF), SlowAPI (rate limit), pytest

## Como rodar localmente

Requisitos: Python 3.12 ou superior.

```bash
# 1. Clonar
git clone https://github.com/bernardogiongo/agroboard.git
cd agroboard

# 2. Ambiente virtual e dependências
python -m venv .venv
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# Linux/macOS:           source .venv/bin/activate
pip install -r requirements.txt

# 3. Configuração
cp .env.example .env        # Windows: copy .env.example .env
# Gere uma SECRET_KEY e cole no .env:
python -c "import secrets; print(secrets.token_hex(32))"

# 4. Rodar
python main.py
```

Abra <http://localhost:8080> e entre com o usuário de demonstração:

- E-mail: `demo@agroboard.example`
- Senha: `demo12345`

Para rodar os testes: `pytest`.

Na primeira execução o banco é criado em `data/agroboard.db` com os dados fictícios. Para recomeçar, apague a pasta `data/`.

## Roadmap

- Gráficos e indicadores por safra mais detalhados
- Exportação de relatórios
- Melhorias de usabilidade no celular
- Mais fontes de cotação de grãos
- Evolução da cobertura de testes

## Sobre o autor

**Bernardo Giongo** — técnico agrícola e estudante do 1º semestre de Análise e Desenvolvimento de Sistemas (ADS). Este projeto une a experiência do campo com desenvolvimento de software.

- GitHub: [github.com/bernardogiongo](https://github.com/bernardogiongo)
- LinkedIn: [linkedin.com/in/bernardo-giongo-00b4672b0](https://www.linkedin.com/in/bernardo-giongo-00b4672b0)

## Licença

© 2026 Bernardo Giongo. Todos os direitos reservados.

O código está público apenas para avaliação e portfólio. Não há permissão de uso, cópia, modificação ou redistribuição sem autorização do autor.

## Como este projeto foi feito

A ideia, as regras do negócio e as decisões de produto são minhas, a partir da minha formação de técnico agrícola. Usei o Claude como assistente de programação para escrever e revisar boa parte do código, e entendo e mantenho cada parte dele.
