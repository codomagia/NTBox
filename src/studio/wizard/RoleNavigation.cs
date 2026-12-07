using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace NTBox.ProjectStudio {
    public sealed partial class ProjectsWindow {
        readonly ListBox roles=new ListBox {BorderThickness=new Thickness(0),HorizontalContentAlignment=HorizontalAlignment.Stretch};
        readonly Dictionary<int,int> lastRoleTabs=new Dictionary<int,int>();
        static readonly int[] TabRoles={0,0,1,1,1,1,1,1,1,1,1,1};
        TabControl projectTabs;
        bool switchingRole;
        UIElement RolePanel() {
            roles.Background=new SolidColorBrush(Color.FromRgb(251,252,253));roles.Template=ProjectListTemplate;roles.ItemContainerStyle=ProjectItemStyle;
            AutomationProperties.SetAutomationId(roles,"project.roles");
            string[] names={"Сбор и отбор","Портативка"};
            foreach(string name in names)roles.Items.Add(new ListBoxItem {Content=Text(name,13,Ink),Margin=new Thickness(5,2,5,2),Padding=new Thickness(6,5,6,4),Background=Brushes.Transparent,BorderThickness=new Thickness(0)});
            roles.SelectedIndex=1;roles.SelectionChanged+=(s,e)=>{if(e.Source==roles)ApplyRole();};
            return new Border {Child=roles,Padding=new Thickness(0,10,0,0),Background=roles.Background,BorderBrush=new SolidColorBrush(Color.FromRgb(237,240,244)),BorderThickness=new Thickness(0,0,1,0)};
        }
        void SetProjectTabs(TabControl tabs) {
            projectTabs=tabs;AutomationProperties.SetAutomationId(tabs,"profile.views");
            tabs.SelectionChanged+=(s,e)=>{if(!switchingRole&&e.Source==tabs&&tabs.SelectedIndex>=0&&((TabItem)tabs.SelectedItem).Visibility==Visibility.Visible)lastRoleTabs[roles.SelectedIndex]=tabs.SelectedIndex;};
            ApplyRole();
        }
        void ApplyRole() {
            if(projectTabs==null)return;
            switchingRole=true;
            try {
                int role=Math.Max(0,roles.SelectedIndex),remembered;
                for(int i=0;i<projectTabs.Items.Count;i++)((TabItem)projectTabs.Items[i]).Visibility=TabRoles[i]==role?Visibility.Visible:Visibility.Collapsed;
                if(!lastRoleTabs.TryGetValue(role,out remembered)||remembered>=projectTabs.Items.Count||TabRoles[remembered]!=role||!((TabItem)projectTabs.Items[remembered]).IsEnabled)
                    remembered=Enumerable.Range(0,projectTabs.Items.Count).First(i=>TabRoles[i]==role&&((TabItem)projectTabs.Items[i]).IsEnabled);
                projectTabs.SelectedIndex=remembered;lastRoleTabs[role]=remembered;
            }finally {switchingRole=false;}
        }
    }
}
