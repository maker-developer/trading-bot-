-- La app puede pedir avisos push: deja su "token de dispositivo" como orden
-- 'register_device' en la bandeja. El bot lo valida (formato hexadecimal) antes de
-- guardarlo. El resto de reglas de 0001 no cambian.
alter table public.bot_commands drop constraint if exists bot_commands_action_check;
alter table public.bot_commands add constraint bot_commands_action_check
  check (action in ('pause', 'resume', 'reset_halt', 'settings', 'register_device'));
