import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export interface ApiChatMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface MonthlyBalance {
  month: number;
  invested_amount: number;
  balance: number;
}

export interface SimulationResult {
  initial_amount?: number;
  monthly_contribution?: number;
  annual_return_percent?: number;
  years?: number;
  months?: number;
  total_invested?: number;
  final_balance?: number;
  projected_balance?: number;
  total_return?: number;
  target_amount?: number;
  months_to_target?: number;
  monthly_balances?: MonthlyBalance[];
}

export interface ComparisonScenario extends SimulationResult {
  name: string;
  final_balance: number;
  monthly_balances: MonthlyBalance[];
}

export interface ChatApiResponse {
  status: 'answered' | 'needs_info' | 'calculated';
  intent?: string;
  reply?: string;
  simulation?: SimulationResult;
  scenarios?: ComparisonScenario[];
}

@Injectable({ providedIn: 'root' })
export class ApiService {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = 'http://localhost:8000/api';

  sendChatMessage(messages: ApiChatMessage[]): Observable<ChatApiResponse> {
    return this.http.post<ChatApiResponse>(`${this.baseUrl}/chat`, { messages });
  }
}
