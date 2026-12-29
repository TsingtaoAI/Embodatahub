<template>
    <q-page class="flex flex-center bg-grey-2">
        <q-card class="q-pa-md shadow-2 my_card" bordered>
            <q-card-section class="text-center">
                <div class="text-grey-9 text-h2 text-weight-bold">
                    {{ $t('error404.title') }}
                </div>
                <div class="text-grey-8 text-h5">
                    {{ $t('error404.notFound') }}
                </div>
            </q-card-section>

            <q-card-section class="text-center q-pt-none">
                <div class="text-grey-8">
                    {{ $t('errorPage.returnQuestion') }}
                    <a
                        href="/"
                        class="text-dark text-weight-bold"
                        style="text-decoration: none"
                        >{{ $t('error404.backHome') }}</a
                    >
                </div>
            </q-card-section>
        </q-card>
    </q-page>
</template>

<script setup lang="ts"></script>
