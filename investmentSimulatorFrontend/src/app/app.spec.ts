import { TestBed } from '@angular/core/testing';
import { App } from './app';

describe('App', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
    }).compileComponents();
  });

  it('should create the app', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    expect(app).toBeTruthy();
  });

  it('should render title', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('h1')?.textContent).toContain('Simulador de investimentos');
  });

  it('should distinguish all-scenario, latest, and numbered chart requests', () => {
    const app = TestBed.createComponent(App).componentInstance as unknown as {
      isAllChartRequest: (content: string) => boolean;
      isLatestChartRequest: (content: string) => boolean;
      getChartSelectionIndexes: (content: string) => number[] | undefined;
    };

    expect(app.isAllChartRequest('Mostre a evolução desses investimentos')).toBe(true);
    expect(app.isAllChartRequest('Me mostre em gráficos')).toBe(false);
    expect(app.isLatestChartRequest('Mostre a última simulação')).toBe(true);
    expect(app.getChartSelectionIndexes('1 e 3')).toEqual([1, 3]);
  });

  it('should filter chart candidates by return rate and monthly contribution', () => {
    type Candidate = {
      key: string;
      name: string;
      initialAmount: number;
      monthlyContribution: number;
      annualReturnPercent: number;
      durationMonths: number;
      monthlyBalances: [];
    };
    const candidates: Candidate[] = [
      {
        key: '12',
        name: 'R$ 100 mil + R$ 2 mil/mês · 12%',
        initialAmount: 100_000,
        monthlyContribution: 2_000,
        annualReturnPercent: 12,
        durationMonths: 60,
        monthlyBalances: [],
      },
      {
        key: '15',
        name: 'R$ 100 mil + R$ 2 mil/mês · 15%',
        initialAmount: 100_000,
        monthlyContribution: 2_000,
        annualReturnPercent: 15,
        durationMonths: 60,
        monthlyBalances: [],
      },
    ];
    const app = TestBed.createComponent(App).componentInstance as unknown as {
      getSpecificChartSelection: (
        content: string,
        scenarios: Candidate[],
      ) => Candidate[] | undefined;
    };

    expect(app.getSpecificChartSelection('12% e 15%', candidates)?.map(({ key }) => key)).toEqual([
      '12',
      '15',
    ]);
    expect(
      app.getSpecificChartSelection('aporte mensal de R$ 2.000', candidates)?.map(({ key }) => key),
    ).toEqual(['12', '15']);
  });
});
