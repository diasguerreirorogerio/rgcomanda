<script setup lang="ts">
/** Horários extras por dia da semana e dias especiais (feriados). */
import type { DiaEspecial, Horario } from './horarios'
import { DIAS } from './horarios'

defineProps<{ temHorario: boolean }>()
const extras = defineModel<Horario[]>('extras', { required: true })
const especiais = defineModel<DiaEspecial[]>('especiais', { required: true })

function novoExtra(): void {
  extras.value = [...extras.value, { inicio: '08:00', fim: '14:00', dias: [5, 6] }]
}
function novoEspecial(): void {
  especiais.value = [
    ...especiais.value,
    { data: '', fechado: true, inicio: '08:00', fim: '14:00', motivo: '' },
  ]
}
function tirar<T>(lista: T[], i: number): T[] {
  return lista.filter((_, n) => n !== i)
}
</script>

<template>
  <div class="horarios">
    <template v-if="temHorario">
      <fieldset v-for="(h, i) in extras" :key="`e${i}`" data-teste="extra">
        <legend>Outro horário</legend>
        <div class="linha">
          <label>Abre <input v-model="h.inicio" type="time" required /></label>
          <label>Fecha <input v-model="h.fim" type="time" required /></label>
          <button type="button" @click="extras = tirar(extras, i)">Remover</button>
        </div>
        <div class="dias-extra">
          <label v-for="(d, n) in DIAS" :key="d">
            <input v-model="h.dias" type="checkbox" :value="n" /> {{ d }}
          </label>
        </div>
      </fieldset>
      <button type="button" data-teste="novo-extra" @click="novoExtra">
        + Outro horário (ex.: fim de semana, jantar)
      </button>
    </template>

    <h4>Feriados e dias especiais</h4>
    <p class="dica">
      Nessas datas vale o que estiver aqui, no lugar do horário normal. O cliente vê o motivo no
      cardápio.
    </p>
    <fieldset v-for="(d, i) in especiais" :key="`d${i}`" data-teste="especial">
      <legend>{{ d.motivo || 'Dia especial' }}</legend>
      <div class="linha">
        <label>Data <input v-model="d.data" type="date" required /></label>
        <label>
          Motivo
          <input v-model="d.motivo" maxlength="60" placeholder="Ex.: Natal" />
        </label>
        <label>
          Nesse dia
          <select v-model="d.fechado">
            <option :value="true">Fechada</option>
            <option :value="false">Horário diferente</option>
          </select>
        </label>
        <template v-if="!d.fechado">
          <label>Abre <input v-model="d.inicio" type="time" required /></label>
          <label>Fecha <input v-model="d.fim" type="time" required /></label>
        </template>
        <button type="button" @click="especiais = tirar(especiais, i)">Remover</button>
      </div>
    </fieldset>
    <button type="button" data-teste="novo-especial" @click="novoEspecial">
      + Feriado ou dia especial
    </button>
  </div>
</template>

<style scoped>
.horarios {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.75rem;
}
h4,
.dica {
  margin: 0;
}
.dica {
  color: var(--cor-texto-suave);
}
fieldset {
  width: 100%;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
}
.linha,
.dias-extra {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: end;
}
.linha label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.dias-extra {
  margin-top: 0.5rem;
}
.dias-extra label {
  display: flex;
  align-items: center;
  gap: 0.375rem;
  min-height: var(--toque-min);
}
</style>
