import { CommonModule } from '@angular/common';
import {
  Component,
  computed,
  effect,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ApiService } from './api.service';
import {
  ChatMessage,
  Conversation,
  ConversationSummary,
} from './models';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './app.component.html',
  styleUrl: './app.component.css',
})
export class AppComponent {
  readonly logoPath = 'assets/logo-himym.png';
  readonly maxContexts = 10;

  conversations = signal<ConversationSummary[]>([]);
  activeConversation = signal<Conversation | null>(null);
  contexts = signal<{ id?: string; page_title?: string; url?: string }[]>([]);
  loading = signal(false);
  message = signal('');

  emptyState = computed(
    () => !this.activeConversation() && !this.loading() && !this.message()
  );

  constructor(private api: ApiService) {
    this.refreshConversations();
  }

  get messageValue(): string {
    return this.message();
  }

  set messageValue(value: string) {
    this.message.set(value);
  }

  refreshConversations(): void {
    this.api.getConversations().subscribe({
      next: (data) => this.conversations.set(data),
      error: () => console.error('Failed to load conversations'),
    });
  }

  selectConversation(id: string): void {
    this.loading.set(true);
    this.api.getConversation(id).subscribe({
      next: (conversation) => {
        this.activeConversation.set(conversation);
        this.contexts.set([]);
      },
      error: () => window.alert('Impossibile aprire la conversazione selezionata.'),
      complete: () => this.loading.set(false),
    });
  }

  createConversation(): void {
    this.activeConversation.set(null);
    this.contexts.set([]);
    this.message.set('');
  }

  async submit(): Promise<void> {
    const content = this.message().trim();
    if (!content) {
      return;
    }

    const now = new Date().toISOString();
    const existing = this.activeConversation();
    const optimistic: Conversation = existing
      ? {
          ...existing,
          updated_at: now,
          messages: [...existing.messages, { role: 'user', content }],
        }
      : {
          id: 'pending',
          title: content.slice(0, 60) || 'Nuova conversazione',
          created_at: now,
          updated_at: now,
          messages: [{ role: 'user', content }],
        };
    this.activeConversation.set(optimistic);

    this.loading.set(true);
    try {
      const conversationId = this.activeConversation()?.id;
      const effectiveConversationId =
        !conversationId || conversationId === 'pending' ? null : conversationId;
      const response = await firstValueFrom(
        this.api.sendMessage({
          message: content,
          conversation_id: effectiveConversationId,
        })
      );
      this.activeConversation.set(response.conversation);
      this.contexts.set(response.contexts.slice(0, this.maxContexts));
      this.message.set('');
      this.refreshConversations();
    } catch (error) {
      window.alert('Errore durante la richiesta al backend. Verifica che sia in esecuzione.');
    } finally {
      this.loading.set(false);
    }
  }

  messagesTrackBy(_index: number, message: ChatMessage): string {
    return `${message.role}-${message.content.slice(0, 20)}`;
  }

  conversationTrackBy(_index: number, conversation: ConversationSummary): string {
    return conversation.id;
  }
}
