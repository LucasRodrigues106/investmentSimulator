import { HttpErrorResponse } from '@angular/common/http';
import {
  AfterViewInit,
  AfterViewChecked,
  Component,
  Directive,
  ElementRef,
  inject,
  Input,
  OnChanges,
  OnDestroy,
  signal,
  ViewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterOutlet } from '@angular/router';
import { marked } from 'marked';
import type { ECharts, EChartsOption } from 'echarts';
import {
  ApiService,
  type ApiChatMessage,
  type ChatApiResponse,
  type ComparisonScenario,
  type MonthlyBalance,
  type SimulationResult,
} from './services/api.service';

let echartsRuntime: Promise<typeof import('echarts/core')> | undefined;

function loadEcharts(): Promise<typeof import('echarts/core')> {
  echartsRuntime ??= Promise.all([
    import('echarts/core'),
    import('echarts/charts'),
    import('echarts/components'),
    import('echarts/renderers'),
  ]).then(([echarts, charts, components, renderers]) => {
    echarts.use([
      charts.BarChart,
      charts.LineChart,
      components.GridComponent,
      components.LegendComponent,
      components.TooltipComponent,
      renderers.CanvasRenderer,
    ]);
    return echarts;
  });
  return echartsRuntime;
}

@Directive({
  selector: '[appEchart]',
  standalone: true,
})
class EchartDirective implements AfterViewInit, OnChanges, OnDestroy {
  @Input('appEchart') option: EChartsOption = {};

  private chart?: ECharts;
  private resizeObserver?: ResizeObserver;
  private destroyed = false;

  constructor(private readonly element: ElementRef<HTMLElement>) {}

  ngAfterViewInit(): void {
    void this.initializeChart();
  }

  private async initializeChart(): Promise<void> {
    const echarts = await loadEcharts();
    if (this.destroyed) {
      return;
    }

    this.chart = echarts.init(this.element.nativeElement);
    this.chart.setOption(this.option);
    this.resizeObserver = new ResizeObserver(() => this.chart?.resize());
    this.resizeObserver.observe(this.element.nativeElement);
  }

  ngOnChanges(): void {
    this.chart?.setOption(this.option, true);
  }

  ngOnDestroy(): void {
    this.destroyed = true;
    this.resizeObserver?.disconnect();
    this.chart?.dispose();
  }
}

interface ComparisonRow {
  month: number;
  investedAmount: number | null;
  values: Array<{
    investedAmount: number | null;
    balance: number | null;
  }>;
  balanceDifference: number | null;
}

interface ChatUiMessage extends ApiChatMessage {
  html: string;
  intent?: string;
  simulation?: SimulationResult;
  scenarios?: ComparisonScenario[];
  comparisonRows?: ComparisonRow[];
  sharedInvestmentAmounts?: boolean;
  chartOption?: EChartsOption;
  chartTitle?: string;
  chartData?: ChartData;
  chartGranularity?: ChartGranularity;
  chartSelectionOptions?: ChartScenario[];
}

type PersistedChatMessage = Omit<ChatUiMessage, 'html' | 'chartOption'>;

interface ChartData {
  simulation?: SimulationResult;
  scenarios?: ComparisonScenario[];
  history?: ChartScenario[];
}

interface ChartScenario {
  key: string;
  name: string;
  initialAmount: number;
  monthlyContribution: number;
  annualReturnPercent: number;
  targetAmount?: number;
  durationMonths: number;
  monthlyBalances: MonthlyBalance[];
}

type ChartGranularity = 'month' | 'year';

type ChartRequestResolution =
  | { kind: 'chart'; chartData: ChartData }
  | { kind: 'choose'; candidates: ChartScenario[]; message?: string }
  | { kind: 'none' };

interface PersistedChatState {
  conversation: ApiChatMessage[];
  messages: PersistedChatMessage[];
  lastCalculation?: ChartData;
  pendingChartSelection?: ChartScenario[];
}

interface SavedConversation extends PersistedChatState {
  id: string;
  title: string;
  updatedAt: number;
}

@Component({
  imports: [RouterOutlet, FormsModule, EchartDirective],
  selector: 'app-root',
  styleUrl: './app.scss',
  templateUrl: './app.html',
})
export class App implements AfterViewChecked {
  private readonly storageKey = 'investment-simulator-conversations';
  private readonly legacyStorageKey = 'investment-simulator-chat';
  private readonly api = inject(ApiService);
  @ViewChild('conversationView')
  private conversationView?: ElementRef<HTMLElement>;
  private conversation: ApiChatMessage[] = [];
  private lastCalculation?: ChartData;
  private chartRequested = false;
  private pendingChartSelection?: ChartScenario[];
  private scrollToBottomAfterRender = false;
  private readonly currencyFormatter = new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: 'BRL',
  });

  protected readonly messages = signal<ChatUiMessage[]>([]);
  protected readonly loading = signal(false);
  protected readonly savedConversations = signal<SavedConversation[]>([]);
  protected readonly activeConversationId = signal<string | null>(null);
  protected draft = '';

  constructor() {
    this.restoreConversations();
  }

  ngAfterViewChecked(): void {
    if (!this.scrollToBottomAfterRender || !this.conversationView) {
      return;
    }

    this.conversationView.nativeElement.scrollTop =
      this.conversationView.nativeElement.scrollHeight;
    this.scrollToBottomAfterRender = false;
  }

  protected startNewConversation(): void {
    const newConversation: SavedConversation = {
      id: this.createConversationId(),
      title: 'Nova conversa',
      updatedAt: Date.now(),
      conversation: [],
      messages: [],
    };
    this.savedConversations.update((conversations) =>
      [newConversation, ...conversations].sort((left, right) => right.updatedAt - left.updatedAt),
    );
    this.loadConversation(newConversation);
    this.persistConversations();
  }

  protected openConversation(id: string): void {
    const selectedConversation = this.savedConversations().find(
      (conversation) => conversation.id === id,
    );
    if (selectedConversation) {
      this.loadConversation(selectedConversation);
    }
  }

  protected sendMessage(): void {
    const content = this.draft.trim();
    if (!content || this.loading()) {
      return;
    }

    this.ensureActiveConversation();

    const pendingSelection = this.pendingChartSelection;
    if (!pendingSelection) {
      if (this.isChartOptOut(content)) {
        this.chartRequested = false;
      } else if (this.isChartRequest(content)) {
        this.chartRequested = true;
      }
    }

    const userMessage: ApiChatMessage = { role: 'user', content };
    const requestHistory = [...this.conversation, userMessage].slice(-20);
    this.conversation = requestHistory;

    this.messages.update((messages) => [...messages, this.createUiMessage(userMessage)]);
    this.persistConversation();
    this.draft = '';

    if (pendingSelection) {
      this.handleChartSelection(content, pendingSelection, requestHistory);
      return;
    }

    if (this.chartRequested && this.lastCalculation && this.isChartOnlyRequest(content)) {
      const resolution = this.resolveChartRequest(content);
      const assistantUiMessage =
        resolution.kind === 'chart'
          ? this.createUiMessage(
              { role: 'assistant', content: 'Aqui está o gráfico solicitado.' },
              undefined,
              true,
              resolution.chartData,
            )
          : resolution.kind === 'choose'
            ? this.createChartSelectionMessage(resolution.candidates, resolution.message)
            : this.createUiMessage({
                role: 'assistant',
                content: 'Ainda não encontrei uma simulação para exibir em gráfico.',
              });
      this.pendingChartSelection = resolution.kind === 'choose' ? resolution.candidates : undefined;
      const assistantMessage: ApiChatMessage = {
        role: 'assistant',
        content: assistantUiMessage.content,
      };
      this.conversation = [...requestHistory, assistantMessage].slice(-20);
      this.messages.update((messages) => [...messages, assistantUiMessage]);
      this.chartRequested = false;
      this.persistConversation();
      return;
    }

    this.loading.set(true);

    this.api.sendChatMessage(requestHistory).subscribe({
      next: (response) => {
        const reply = response.reply ?? 'A API não retornou uma resposta.';
        const assistantMessage: ApiChatMessage = {
          role: 'assistant',
          content: reply,
        };
        const hasCalculation = Boolean(response.simulation || response.scenarios);
        if (hasCalculation) {
          this.lastCalculation = {
            simulation: response.simulation,
            scenarios: response.scenarios,
          };
        }
        this.conversation = [...requestHistory, assistantMessage].slice(-20);
        this.messages.update((messages) => [
          ...messages,
          this.createUiMessage(assistantMessage, response),
        ]);
        if (this.chartRequested) {
          const resolution = this.resolveChartRequest(content);
          if (resolution.kind === 'chart') {
            const chartUiMessage = this.createUiMessage(
              assistantMessage,
              response,
              true,
              resolution.chartData,
            );
            const messageIndex = this.messages().length - 1;
            this.messages.update((messages) =>
              messages.map((message, index) => (index === messageIndex ? chartUiMessage : message)),
            );
            this.chartRequested = false;
          } else if (resolution.kind === 'choose') {
            const promptMessage = this.createChartSelectionMessage(
              resolution.candidates,
              resolution.message,
            );
            this.pendingChartSelection = resolution.candidates;
            const apiMessage: ApiChatMessage = {
              role: 'assistant',
              content: promptMessage.content,
            };
            this.conversation = [...this.conversation, apiMessage].slice(-20);
            this.messages.update((messages) => [...messages, promptMessage]);
            this.chartRequested = false;
          } else {
            this.chartRequested = false;
          }
        }
        this.loading.set(false);
        this.persistConversation();
      },
      error: (error: unknown) => {
        const errorMessage: ApiChatMessage = {
          role: 'assistant',
          content: this.getApiErrorMessage(error),
        };

        this.messages.update((messages) => [...messages, this.createUiMessage(errorMessage)]);
        this.loading.set(false);
        this.persistConversation();
      },
    });
  }

  protected handleComposerKeydown(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.sendMessage();
    }
  }

  protected formatBrl(value: number | null | undefined): string {
    return typeof value === 'number' && Number.isFinite(value)
      ? this.currencyFormatter.format(value)
      : '—';
  }

  private createUiMessage(
    message: ApiChatMessage,
    response?: ChatApiResponse,
    showChart = false,
    chartData?: ChartData,
  ): ChatUiMessage {
    const scenarios = response?.scenarios;
    const simulation = response?.simulation;
    const chartSimulation = chartData?.simulation;
    const chartScenarios = chartData?.scenarios;
    const chartGranularity: ChartGranularity = 'month';
    const chartOption = showChart ? this.createChartOption(chartData, chartGranularity) : undefined;

    return {
      ...message,
      intent: response?.intent,
      html: marked.parse(message.content, { async: false, breaks: true }),
      simulation,
      scenarios,
      comparisonRows: scenarios ? this.createComparisonRows(scenarios) : undefined,
      sharedInvestmentAmounts: scenarios ? this.hasSharedInvestmentAmounts(scenarios) : undefined,
      chartOption,
      chartData: chartOption ? chartData : undefined,
      chartGranularity: chartOption ? chartGranularity : undefined,
      chartTitle: chartData?.history?.length
        ? `Evolução das simulações · até ${Math.ceil(
            Math.max(...chartData.history.map((scenario) => scenario.durationMonths)) / 12,
          )} anos`
        : chartSimulation
          ? 'Evolução do investimento'
          : chartScenarios
            ? 'Evolução dos saldos por cenário'
            : undefined,
    };
  }

  protected setChartGranularity(messageIndex: number, granularity: ChartGranularity): void {
    this.messages.update((messages) =>
      messages.map((message, index) => {
        if (index !== messageIndex || !message.chartData) {
          return message;
        }

        return {
          ...message,
          chartGranularity: granularity,
          chartOption: this.createChartOption(message.chartData, granularity),
        };
      }),
    );
    this.persistConversation();
  }

  private restoreConversations(): void {
    try {
      const savedState = localStorage.getItem(this.storageKey);
      if (savedState) {
        const parsed = JSON.parse(savedState) as unknown;
        if (Array.isArray(parsed)) {
          const conversations = parsed.filter((item) => this.isSavedConversation(item));
          this.savedConversations.set(
            conversations.sort((left, right) => right.updatedAt - left.updatedAt),
          );
          if (conversations.length > 0) {
            this.loadConversation(conversations[0]);
            return;
          }
        }
      }

      const legacyState = localStorage.getItem(this.legacyStorageKey);
      if (!legacyState) {
        return;
      }

      const state = JSON.parse(legacyState) as PersistedChatState;
      if (!Array.isArray(state.conversation) || !Array.isArray(state.messages)) {
        return;
      }

      const messages = state.messages.filter((message) => this.isPersistedChatMessage(message));
      const legacyConversation: SavedConversation = {
        id: this.createConversationId(),
        title: this.getConversationTitle(messages),
        updatedAt: Date.now(),
        conversation: state.conversation.filter((message) => this.isApiChatMessage(message)),
        messages,
        lastCalculation: state.lastCalculation,
        pendingChartSelection: state.pendingChartSelection,
      };
      this.savedConversations.set([legacyConversation]);
      this.loadConversation(legacyConversation);
      this.persistConversations();
      localStorage.removeItem(this.legacyStorageKey);
    } catch {
      // Ignore unavailable storage or invalid saved data and start a fresh chat.
    }
  }

  private persistConversation(): void {
    const activeId = this.activeConversationId();
    if (!activeId) {
      return;
    }

    const messages = this.messages().map(({ html, chartOption, ...message }) => message);
    const savedConversation: SavedConversation = {
      id: activeId,
      title: this.getConversationTitle(messages),
      updatedAt: Date.now(),
      conversation: this.conversation,
      messages,
      lastCalculation: this.lastCalculation,
      pendingChartSelection: this.pendingChartSelection,
    };
    this.savedConversations.update((conversations) =>
      [savedConversation, ...conversations.filter(({ id }) => id !== activeId)].sort(
        (left, right) => right.updatedAt - left.updatedAt,
      ),
    );
    this.persistConversations();
  }

  private persistConversations(): void {
    try {
      localStorage.setItem(this.storageKey, JSON.stringify(this.savedConversations()));
    } catch {
      // Storage can be unavailable or full; the chat remains usable in memory.
    }
  }

  private ensureActiveConversation(): void {
    if (this.activeConversationId()) {
      return;
    }

    const conversation: SavedConversation = {
      id: this.createConversationId(),
      title: 'Nova conversa',
      updatedAt: Date.now(),
      conversation: [],
      messages: [],
    };
    this.activeConversationId.set(conversation.id);
    this.savedConversations.update((conversations) => [conversation, ...conversations]);
  }

  private loadConversation(conversation: SavedConversation): void {
    this.scrollToBottomAfterRender = true;
    this.activeConversationId.set(conversation.id);
    this.conversation = conversation.conversation
      .filter((message) => this.isApiChatMessage(message))
      .slice(-20);
    this.lastCalculation = conversation.lastCalculation;
    this.pendingChartSelection = conversation.pendingChartSelection;
    const restoredMessages = conversation.messages
      .filter((message) => this.isPersistedChatMessage(message))
      .map((message) => ({
        ...message,
        html: marked.parse(message.content, { async: false, breaks: true }),
        chartOption:
          message.chartData && message.chartGranularity
            ? this.createChartOption(message.chartData, message.chartGranularity)
            : undefined,
      }));
    this.messages.set(restoredMessages);
  }

  private createConversationId(): string {
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`;
  }

  private getConversationTitle(messages: PersistedChatMessage[]): string {
    const firstUserMessage = messages.find((message) => message.role === 'user')?.content;
    if (!firstUserMessage) {
      return 'Nova conversa';
    }

    const normalizedTitle = firstUserMessage.replace(/\s+/g, ' ').trim();
    return normalizedTitle.length > 42 ? `${normalizedTitle.slice(0, 42)}…` : normalizedTitle;
  }

  protected formatConversationDate(timestamp: number): string {
    return new Intl.DateTimeFormat('pt-BR', {
      dateStyle: 'short',
      timeStyle: 'short',
    }).format(timestamp);
  }

  private isApiChatMessage(value: unknown): value is ApiChatMessage {
    if (typeof value !== 'object' || value === null) {
      return false;
    }

    const message = value as Partial<ApiChatMessage>;
    return (
      (message.role === 'user' || message.role === 'assistant') &&
      typeof message.content === 'string'
    );
  }

  private isPersistedChatMessage(value: unknown): value is PersistedChatMessage {
    return this.isApiChatMessage(value);
  }

  private isSavedConversation(value: unknown): value is SavedConversation {
    if (typeof value !== 'object' || value === null) {
      return false;
    }

    const conversation = value as Partial<SavedConversation>;
    return (
      typeof conversation.id === 'string' &&
      typeof conversation.title === 'string' &&
      typeof conversation.updatedAt === 'number' &&
      Array.isArray(conversation.conversation) &&
      Array.isArray(conversation.messages)
    );
  }

  private createChartOption(
    chartData: ChartData | undefined,
    granularity: ChartGranularity,
  ): EChartsOption | undefined {
    if (chartData?.history?.length) {
      return this.createHistoryChart(chartData.history, granularity);
    }
    if (chartData?.simulation) {
      return this.createSimulationChart(chartData.simulation, granularity);
    }
    if (chartData?.scenarios?.length) {
      return this.createComparisonChart(chartData.scenarios, granularity);
    }
    return undefined;
  }

  private getChartScenariosForMessage(message: ChatUiMessage): ChartScenario[] {
    if (message.scenarios?.length) {
      return message.scenarios
        .filter((scenario) => scenario.monthly_balances.length > 0)
        .map((scenario) => {
          const initialAmount = scenario.initial_amount ?? 0;
          const monthlyContribution = scenario.monthly_contribution ?? 0;
          const annualReturnPercent = scenario.annual_return_percent ?? 0;
          const durationMonths = scenario.monthly_balances.length;
          return {
            key: this.getScenarioKey(initialAmount, monthlyContribution, annualReturnPercent),
            name: this.getChartScenarioName(
              initialAmount,
              monthlyContribution,
              annualReturnPercent,
              undefined,
              durationMonths,
            ),
            initialAmount,
            monthlyContribution,
            annualReturnPercent,
            durationMonths,
            monthlyBalances: scenario.monthly_balances,
          };
        });
    }

    if (!message.simulation) {
      return [];
    }

    const simulation = message.simulation;
    const monthlyBalances = this.getMonthlyBalances(simulation);
    if (!monthlyBalances.length) {
      return [];
    }

    const initialAmount = simulation.initial_amount ?? 0;
    const monthlyContribution = simulation.monthly_contribution ?? 0;
    const annualReturnPercent = simulation.annual_return_percent ?? 0;
    const durationMonths = monthlyBalances[monthlyBalances.length - 1].month;
    return [
      {
        key: this.getScenarioKey(initialAmount, monthlyContribution, annualReturnPercent),
        name: this.getChartScenarioName(
          initialAmount,
          monthlyContribution,
          annualReturnPercent,
          simulation.target_amount,
          durationMonths,
        ),
        initialAmount,
        monthlyContribution,
        annualReturnPercent,
        targetAmount: simulation.target_amount,
        durationMonths,
        monthlyBalances,
      },
    ];
  }

  private getConversationChartScenarios(): ChartScenario[] {
    const allScenarios = this.messages()
      .filter((message) => message.role === 'assistant')
      .flatMap((message) => this.getChartScenariosForMessage(message));
    const uniqueByInputs = new Map<string, ChartScenario>();
    for (const scenario of allScenarios) {
      const current = uniqueByInputs.get(scenario.key);
      if (!current || scenario.durationMonths > current.durationMonths) {
        uniqueByInputs.set(scenario.key, scenario);
      }
    }
    return [...uniqueByInputs.values()];
  }

  private getLatestChartScenarios(): ChartScenario[] {
    const messages = this.messages();
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const message = messages[index];
      if (message.role !== 'assistant') {
        continue;
      }
      const scenarios = this.getChartScenariosForMessage(message);
      if (scenarios.length) {
        return this.deduplicateChartScenarios(scenarios);
      }
    }
    return [];
  }

  private deduplicateChartScenarios(scenarios: ChartScenario[]): ChartScenario[] {
    const uniqueByInputs = new Map<string, ChartScenario>();
    for (const scenario of scenarios) {
      const current = uniqueByInputs.get(scenario.key);
      if (!current || scenario.durationMonths > current.durationMonths) {
        uniqueByInputs.set(scenario.key, scenario);
      }
    }
    return [...uniqueByInputs.values()];
  }

  private resolveChartRequest(content: string): ChartRequestResolution {
    const candidates = this.getConversationChartScenarios();
    if (!candidates.length) {
      return { kind: 'none' };
    }

    const explicitSelection = this.getSpecificChartSelection(content, candidates);
    if (this.isAllChartRequest(content) && explicitSelection === undefined) {
      return { kind: 'chart', chartData: { history: candidates } };
    }
    if (this.isLatestChartRequest(content)) {
      const latest = this.getLatestChartScenarios();
      return {
        kind: 'chart',
        chartData: { history: latest.length ? latest : candidates.slice(-1) },
      };
    }
    if (explicitSelection !== undefined) {
      return explicitSelection.length
        ? { kind: 'chart', chartData: { history: explicitSelection } }
        : {
            kind: 'choose',
            candidates,
            message: 'Não encontrei uma simulação com esses critérios.',
          };
    }
    if (this.isAllChartRequest(content)) {
      return { kind: 'chart', chartData: { history: candidates } };
    }
    if (this.isImmediateChartFollowUp() || candidates.length === 1) {
      const latest = this.getLatestChartScenarios();
      return {
        kind: 'chart',
        chartData: { history: latest.length ? latest : candidates.slice(-1) },
      };
    }
    return { kind: 'choose', candidates };
  }

  private isAllChartRequest(content: string): boolean {
    const normalized = this.normalizeText(content);
    return (
      /\b(?:todos?|todas?)\b/.test(normalized) ||
      /\b(?:desses|dessas)\b.{0,48}\b(?:investimentos|simulacoes|cenarios)\b/.test(normalized) ||
      /\b(?:historico completo|toda a conversa|comparacao geral)\b/.test(normalized)
    );
  }

  private isLatestChartRequest(content: string): boolean {
    const normalized = this.normalizeText(content);
    return /\b(?:ultima|ultimo|mais recente|essa simulacao|esse cenario|simulacao atual|cenario atual)\b/.test(
      normalized,
    );
  }

  private isImmediateChartFollowUp(): boolean {
    const messages = this.messages();
    const latest = messages[messages.length - 1];
    if (latest?.role === 'assistant') {
      return Boolean(latest.simulation || latest.scenarios?.length);
    }
    const previous = messages[messages.length - 2];
    return (
      previous?.role === 'assistant' && Boolean(previous.simulation || previous.scenarios?.length)
    );
  }

  private getSpecificChartSelection(
    content: string,
    candidates: ChartScenario[],
  ): ChartScenario[] | undefined {
    const normalized = this.normalizeText(content);
    const indexes = this.getChartSelectionIndexes(normalized);
    if (indexes) {
      return candidates.filter((_, index) => indexes.includes(index + 1));
    }

    const rates = [...normalized.matchAll(/(\d+(?:[.,]\d+)?)\s*(?:%|por cento)/g)].map((match) =>
      Number(match[1].replace(',', '.')),
    );
    const amounts = this.getChartAmountSelections(normalized);
    if (!rates.length && !amounts.length) {
      return undefined;
    }

    return candidates.filter((scenario) => {
      const rateMatches =
        !rates.length ||
        rates.some((rate) => Math.abs(scenario.annualReturnPercent - rate) < 0.005);
      const amountMatches = amounts.every((selection) => {
        const values =
          selection.field === 'initial'
            ? [scenario.initialAmount]
            : selection.field === 'monthly'
              ? [scenario.monthlyContribution]
              : selection.field === 'target'
                ? [scenario.targetAmount]
                : [scenario.initialAmount, scenario.monthlyContribution, scenario.targetAmount];
        return values.some(
          (value) => typeof value === 'number' && Math.abs(value - selection.amount) < 0.01,
        );
      });
      return rateMatches && amountMatches;
    });
  }

  private getChartSelectionIndexes(normalized: string): number[] | undefined {
    const namedIndexes = [...normalized.matchAll(/\b(?:cenario|opcao)\s*(\d+)\b/g)].map((match) =>
      Number(match[1]),
    );
    if (namedIndexes.length) {
      return [...new Set(namedIndexes)];
    }
    if (!/^\s*\d+(?:\s*(?:,|e|ou)\s*\d+)*\s*(?:por favor)?\s*$/.test(normalized)) {
      return undefined;
    }
    const indexes = normalized.match(/\d+/g)?.map(Number);
    return indexes?.length ? [...new Set(indexes)] : undefined;
  }

  private getChartAmountSelections(
    normalized: string,
  ): Array<{ amount: number; field?: 'initial' | 'monthly' | 'target' }> {
    const selections: Array<{ amount: number; field?: 'initial' | 'monthly' | 'target' }> = [];
    const currencyPattern = /r\$\s*(\d[\d.]*(?:,\d+)?)\s*(milhoes|milhao|mil|mi)?\b/g;
    for (const match of normalized.matchAll(currencyPattern)) {
      const amount = this.parseBrazilianAmount(match[1], match[2]);
      if (amount === undefined) {
        continue;
      }
      const prefix = normalized.slice(Math.max(0, (match.index ?? 0) - 36), match.index);
      const field = /\b(?:mensal|mensais|por mes)\b/.test(prefix)
        ? 'monthly'
        : /\b(?:inicial|iniciais)\b/.test(prefix)
          ? 'initial'
          : /\bmeta\b/.test(prefix)
            ? 'target'
            : undefined;
      selections.push({ amount, field });
    }
    return selections;
  }

  private parseBrazilianAmount(rawAmount: string, multiplier?: string): number | undefined {
    const normalizedAmount = rawAmount.includes(',')
      ? rawAmount.replace(/\./g, '').replace(',', '.')
      : rawAmount.replace(/\.(?=\d{3}(?:$|\.))/g, '');
    const amount = Number(normalizedAmount);
    if (!Number.isFinite(amount)) {
      return undefined;
    }
    if (multiplier === 'mil') {
      return amount * 1000;
    }
    if (multiplier === 'mi' || multiplier?.startsWith('milh')) {
      return amount * 1_000_000;
    }
    return amount;
  }

  private createChartSelectionMessage(
    candidates: ChartScenario[],
    message = 'Qual simulação você quer ver no gráfico?',
  ): ChatUiMessage {
    const options = candidates.map((scenario, index) => `${index + 1}. ${scenario.name}`);
    const content = [
      message,
      '',
      ...options,
      '',
      'Responda com os números (por exemplo, “1 e 3”), uma taxa/valor, “última” ou “todas”.',
    ].join('\n');
    return {
      ...this.createUiMessage({ role: 'assistant', content }),
      chartSelectionOptions: candidates,
    };
  }

  private handleChartSelection(
    content: string,
    candidates: ChartScenario[],
    requestHistory: ApiChatMessage[],
  ): void {
    const normalized = this.normalizeText(content);
    let chartData: ChartData | undefined;
    let assistantMessage: ChatUiMessage | undefined;
    const cancelSelection = /\b(?:nenhum|nenhuma|nao quero|cancela|cancelar)\b/.test(normalized);

    if (cancelSelection) {
      this.pendingChartSelection = undefined;
      assistantMessage = this.createUiMessage({
        role: 'assistant',
        content: 'Tudo bem. Não vou gerar o gráfico. Você pode pedir outro quando quiser.',
      });
    } else if (
      this.isAllChartRequest(content) ||
      /\b(?:tanto faz|qualquer um|qualquer uma)\b/.test(normalized)
    ) {
      chartData = { history: candidates };
    } else if (this.isLatestChartRequest(content)) {
      const latest = this.getLatestChartScenarios();
      chartData = { history: latest.length ? latest : candidates.slice(-1) };
    } else {
      const selection = this.getSpecificChartSelection(content, candidates);
      if (selection?.length) {
        chartData = { history: selection };
      }
    }

    if (chartData) {
      this.pendingChartSelection = undefined;
      assistantMessage = this.createUiMessage(
        { role: 'assistant', content: 'Aqui está o gráfico dos cenários escolhidos.' },
        undefined,
        true,
        chartData,
      );
    } else if (!assistantMessage) {
      assistantMessage = this.createChartSelectionMessage(
        candidates,
        'Não consegui identificar sua escolha. Selecione uma ou mais opções:',
      );
      this.pendingChartSelection = candidates;
    }

    if (!assistantMessage) {
      return;
    }
    const apiMessage: ApiChatMessage = {
      role: 'assistant',
      content: assistantMessage.content,
    };
    this.conversation = [...requestHistory, apiMessage].slice(-20);
    this.messages.update((messages) => [...messages, assistantMessage]);
    this.persistConversation();
  }

  private getChartScenarioName(
    initialAmount: number,
    monthlyContribution: number,
    annualReturnPercent: number,
    targetAmount?: number,
    durationMonths?: number,
  ): string {
    const durationLabel = durationMonths ? ` · ${this.formatDuration(durationMonths)}` : '';
    if (targetAmount !== undefined) {
      return `Meta ${this.formatBrl(targetAmount)} · ${this.formatBrl(monthlyContribution)}/mês · ${annualReturnPercent}% a.a.${durationLabel}`;
    }

    const initialLabel =
      initialAmount > 0 ? `${this.formatBrl(initialAmount)} iniciais` : 'Sem aporte inicial';
    const contributionLabel =
      monthlyContribution > 0
        ? `+ ${this.formatBrl(monthlyContribution)}/mês`
        : 'sem aporte mensal';

    return `${initialLabel} · ${contributionLabel} · ${annualReturnPercent}% a.a.${durationLabel}`;
  }

  private getScenarioKey(
    initialAmount: number,
    monthlyContribution: number,
    annualReturnPercent: number,
  ): string {
    return [initialAmount, monthlyContribution, annualReturnPercent].join(':');
  }

  private formatDuration(durationMonths: number): string {
    if (durationMonths % 12 === 0) {
      const years = durationMonths / 12;
      return `${years} ${years === 1 ? 'ano' : 'anos'}`;
    }
    return `${durationMonths} meses`;
  }

  private createHistoryChart(
    scenarios: ChartScenario[],
    granularity: ChartGranularity,
  ): EChartsOption {
    const maxMonth = Math.max(0, ...scenarios.map((scenario) => scenario.durationMonths));
    const chartMonths =
      granularity === 'year'
        ? [
            0,
            ...Array.from({ length: Math.floor(maxMonth / 12) }, (_, index) => (index + 1) * 12),
            ...(maxMonth > 0 && maxMonth % 12 !== 0 ? [maxMonth] : []),
          ]
        : Array.from({ length: maxMonth + 1 }, (_, month) => month);
    const periods = chartMonths.map((month) => (granularity === 'year' ? month / 12 : month));
    const series: NonNullable<EChartsOption['series']> = scenarios.map((scenario) => {
      const balances = new Map(
        scenario.monthlyBalances.map((balance) => [balance.month, balance.balance]),
      );
      balances.set(0, scenario.initialAmount);

      return {
        name: scenario.name,
        type: 'line',
        showSymbol: false,
        connectNulls: false,
        data: chartMonths.map((month) =>
          month <= scenario.durationMonths ? (balances.get(month) ?? null) : null,
        ),
      };
    });

    return this.createBaseChartOption(periods, granularity === 'year' ? 'Ano' : 'Mês', series);
  }

  private createSimulationChart(
    simulation: SimulationResult,
    granularity: ChartGranularity,
  ): EChartsOption {
    const monthlyBalances = this.getMonthlyBalances(simulation);
    const displayedBalances =
      granularity === 'year' ? this.getYearEndBalances(monthlyBalances) : monthlyBalances;
    return this.createBaseChartOption(
      displayedBalances.map((balance) =>
        granularity === 'year' ? Math.ceil(balance.month / 12) : balance.month,
      ),
      granularity === 'year' ? 'Ano' : 'Mês',
      [
        {
          name: 'Saldo',
          type: 'bar',
          data: displayedBalances.map((balance) => balance.balance),
        },
        {
          name: 'Total investido',
          type: 'bar',
          data: displayedBalances.map((balance) => balance.invested_amount),
        },
      ],
    );
  }

  private getMonthlyBalances(simulation: SimulationResult): MonthlyBalance[] {
    if (simulation.monthly_balances?.length) {
      return simulation.monthly_balances;
    }
    const durationMonths =
      simulation.months ?? (simulation.years === undefined ? undefined : simulation.years * 12);
    if (
      durationMonths === undefined ||
      simulation.annual_return_percent === undefined ||
      simulation.monthly_contribution === undefined
    ) {
      return [];
    }

    const monthlyRate = Math.pow(1 + simulation.annual_return_percent / 100, 1 / 12) - 1;
    const monthlyBalances: MonthlyBalance[] = [];
    let balance = simulation.initial_amount ?? 0;
    let investedAmount = balance;

    for (let month = 1; month <= durationMonths; month += 1) {
      balance = balance * (1 + monthlyRate) + simulation.monthly_contribution;
      investedAmount += simulation.monthly_contribution;
      monthlyBalances.push({
        month,
        invested_amount: Math.round(investedAmount * 100) / 100,
        balance: Math.round(balance * 100) / 100,
      });
    }

    return monthlyBalances;
  }

  private createComparisonChart(
    scenarios: ComparisonScenario[],
    granularity: ChartGranularity,
  ): EChartsOption {
    const balancesByScenario = scenarios.map((scenario) =>
      granularity === 'year'
        ? this.getYearEndBalances(scenario.monthly_balances)
        : scenario.monthly_balances,
    );
    const periodCount = Math.max(0, ...balancesByScenario.map((balances) => balances.length));
    return this.createBaseChartOption(
      Array.from({ length: periodCount }, (_, index) => index + 1),
      granularity === 'year' ? 'Ano' : 'Mês',
      scenarios.map((scenario, index) => ({
        name: scenario.name,
        type: 'bar',
        data: balancesByScenario[index].map((period) => period.balance),
      })),
    );
  }

  private createBaseChartOption(
    periods: number[],
    periodName: string,
    series: NonNullable<EChartsOption['series']>,
  ): EChartsOption {
    return {
      animationDuration: 450,
      grid: { top: 42, right: 24, bottom: 28, left: 18, containLabel: true },
      legend: {
        type: 'scroll',
        orient: 'horizontal',
        top: 4,
        left: 8,
        right: 8,
        width: '96%',
        pageIconSize: 10,
        textStyle: {
          color: '#c4cbd4',
          width: 290,
          overflow: 'truncate',
        },
      },
      tooltip: {
        trigger: 'axis',
        confine: true,
        valueFormatter: (value) => this.formatBrl(Number(value)),
      },
      xAxis: {
        type: 'category',
        name: periodName,
        nameLocation: 'middle',
        nameGap: 25,
        data: periods,
        axisLabel: { color: '#b8c0cc' },
        axisLine: { lineStyle: { color: '#596575' } },
      },
      yAxis: {
        type: 'value',
        axisLabel: {
          color: '#b8c0cc',
          formatter: (value: number) => this.formatCompactBrl(value),
        },
        splitLine: { lineStyle: { color: '#414854' } },
      },
      series,
    };
  }

  private getYearEndBalances(monthlyBalances: MonthlyBalance[]): MonthlyBalance[] {
    const lastIndex = monthlyBalances.length - 1;
    return monthlyBalances.filter(
      (balance, index) => balance.month % 12 === 0 || index === lastIndex,
    );
  }

  private formatCompactBrl(value: number): string {
    return new Intl.NumberFormat('pt-BR', {
      style: 'currency',
      currency: 'BRL',
      notation: 'compact',
      maximumFractionDigits: 1,
    }).format(value);
  }

  private isChartRequest(content: string): boolean {
    const normalized = this.normalizeText(content);
    return /\b(?:graficos?|echarts|plot(?:ar|agem)?)\b/.test(normalized);
  }

  private isChartOptOut(content: string): boolean {
    const normalized = this.normalizeText(content);
    return /\b(?:sem|nao|dispenso)\b.{0,32}\b(?:graficos?|echarts|plot(?:ar|agem)?)\b/.test(
      normalized,
    );
  }

  private isChartOnlyRequest(content: string): boolean {
    const normalized = this.normalizeText(content);
    const asksForCalculation =
      /\b(?:calcule|calcular|simule|simular|compare|comparar|projete|projetar)\b/.test(
        normalized,
      ) ||
      /\bquanto (?:terei|fica|preciso|vou|posso)\b/.test(normalized) ||
      /\b(?:preciso investir|quero investir|vou investir|investirei)\b/.test(normalized);
    return this.isChartRequest(content) && !asksForCalculation;
  }

  private normalizeText(value: string): string {
    return value
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase();
  }

  private createComparisonRows(scenarios: ComparisonScenario[]): ComparisonRow[] {
    const rowCount = Math.max(0, ...scenarios.map((scenario) => scenario.monthly_balances.length));

    return Array.from({ length: rowCount }, (_, index) => {
      const values = scenarios.map((scenario) => {
        const month = scenario.monthly_balances[index];
        return month
          ? {
              investedAmount: month.invested_amount,
              balance: month.balance,
            }
          : { investedAmount: null, balance: null };
      });

      return {
        month: index + 1,
        investedAmount:
          values.find((value) => value.investedAmount !== null)?.investedAmount ?? null,
        values,
        balanceDifference:
          values.length === 2 && values[0].balance !== null && values[1].balance !== null
            ? values[1].balance - values[0].balance
            : null,
      };
    });
  }

  private hasSharedInvestmentAmounts(scenarios: ComparisonScenario[]): boolean {
    if (scenarios.length < 2) {
      return false;
    }

    const sameAmount = (field: 'initial_amount' | 'monthly_contribution'): boolean => {
      const amounts = scenarios.map((scenario) => scenario[field]);
      if (amounts.some((amount) => typeof amount !== 'number')) {
        return false;
      }

      const firstAmount = Math.round((amounts[0] as number) * 100);
      return amounts.every((amount) => Math.round((amount as number) * 100) === firstAmount);
    };

    return sameAmount('initial_amount') && sameAmount('monthly_contribution');
  }

  private getApiErrorMessage(error: unknown): string {
    if (error instanceof HttpErrorResponse) {
      const detail = error.error?.detail;
      if (typeof detail === 'string') {
        return detail;
      }

      if (error.status === 0) {
        return 'Não foi possível conectar à API. Verifique se o FastAPI está rodando em http://localhost:8000.';
      }
    }

    return 'Ocorreu um erro ao enviar sua mensagem. Tente novamente.';
  }
}
