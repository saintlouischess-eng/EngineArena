/*
 * Engine Arena durability test peer. This is deliberately not a chess engine.
 * It recognises three roots, ignores the colour, and has a fixed, legal reply
 * for each ply. At equal 1+0, this exercises both colours and all results.
 * gcc -O2 -std=c11 -Wall -Wextra scripts/scale_fixture.c -o scale-fixture.exe
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static const char *const games[3][9]={
    {"f2f3","e7e5","g2g4","d8h4"},
    {"f1c4","b8c6","d1h5","g8f6","h5f7"},
    {"g1f3","g8f6","f3g1","f6g8","g1f3","g8f6","f3g1","f6g8"}
};
int main(int argc, char **argv) {
    int game=-1,ply=0,version=argc>1?atoi(argv[1]):1;
    char in[32768];
    setvbuf(stdout,NULL,_IONBF,0);
    while(fgets(in,sizeof in,stdin)){
        in[strcspn(in,"\r\n")]='\0';
        if(!strcmp(in,"uci")){
            printf("id name Scale Fixture %d\nid author Engine Arena tests\n",version);
            puts("option name Hash type spin default 1 min 1 max 16");
            puts("option name Threads type spin default 1 min 1 max 2");
            puts("option name Clear Hash type button");
            puts("uciok");
        }else if(!strcmp(in,"isready")) puts("readyok");
        else if(!strcmp(in,"ucinewgame")) game=-1;
        else if(!strncmp(in,"position fen ",13)){
            const char *pos=strstr(in," moves ");
            game=strstr(in,"4p3/4P3")?1:strstr(in,"3p4/3P4")?2:0;
            ply=0;
            if(pos) {
                pos+=7;
                while(*pos && ply<8){
                    if(!games[game][ply] || strncmp(pos,games[game][ply],4)!=0){
                        game=-1;break;
                    }
                    ++ply;
                    pos=strchr(pos,' ');
                    if(!pos)break;
                    ++pos;
                }
            }
        }else if(!strncmp(in,"go ",3)){
            const char *move=game>=0?games[game][ply]:NULL;
            if(!move || !strstr(in,"wtime") || !strstr(in,"btime"))puts("bestmove 0000");
            else {
                printf("info depth %d score cp %d nodes 20 time 1 nps 20000 pv %s\n",ply+1,game==2?0:ply*10,move);
                printf("bestmove %s\n",move);
            }
        }else if(!strcmp(in,"quit"))break;
    }
    return 0;
}
