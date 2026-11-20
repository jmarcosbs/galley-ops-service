import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('orders', '0023_orderdispatch'),
        ('telegram', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketCloseDraft',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='criado em')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='atualizado em')),
                ('chat_id', models.BigIntegerField()),
                ('source_message_id', models.BigIntegerField()),
                ('summary_message_id', models.BigIntegerField(blank=True, null=True)),
                ('transcript', models.TextField(blank=True)),
                ('table_number', models.PositiveIntegerField(blank=True, null=True)),
                ('is_outside', models.BooleanField(default=False)),
                ('version', models.PositiveIntegerField(default=1)),
                ('status', models.CharField(choices=[('processing', 'Processando'), ('awaiting_confirmation', 'Aguardando confirmação'), ('settling', 'Fechando'), ('confirmed', 'Confirmado'), ('cancelled', 'Cancelado'), ('expired', 'Expirado'), ('failed', 'Falhou'), ('needs_review', 'Requer conferência')], default='processing', max_length=24)),
                ('expires_at', models.DateTimeField(blank=True, null=True)),
                ('failure_code', models.CharField(blank=True, max_length=100)),
                ('delivered_status', models.CharField(blank=True, max_length=24)),
                ('delivery_lease_until', models.DateTimeField(blank=True, null=True)),
                ('settling_since', models.DateTimeField(blank=True, null=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('settlement', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='orders.ticketsettlement')),
                ('source', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='close_draft', to='telegram.telegramupdate')),
                ('ticket', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='orders.ticket')),
            ],
        ),
    ]
