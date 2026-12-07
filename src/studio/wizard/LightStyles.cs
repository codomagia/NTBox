using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;

namespace NTBox.ProjectStudio {
    public sealed partial class ProjectsWindow {
        static void ApplyLightStyles(Window window) {
            var resources=(ResourceDictionary)XamlReader.Parse(@"<ResourceDictionary xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'>
              <Style TargetType='TabControl'>
                <Setter Property='BorderThickness' Value='0'/><Setter Property='Background' Value='Transparent'/>
                <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='TabControl'>
                  <DockPanel><TabPanel DockPanel.Dock='Top' IsItemsHost='True' Margin='0,0,0,6'/><ContentPresenter x:Name='PART_SelectedContentHost' ContentSource='SelectedContent'/></DockPanel>
                </ControlTemplate></Setter.Value></Setter>
              </Style>
              <Style TargetType='TabItem'>
                <Setter Property='Background' Value='Transparent'/><Setter Property='Foreground' Value='#687482'/><Setter Property='Padding' Value='8,4'/>
                <Setter Property='FocusVisualStyle' Value='{x:Null}'/>
                <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='TabItem'>
                  <Border x:Name='Line' Background='Transparent' BorderBrush='Transparent' BorderThickness='0,0,0,1' Padding='{TemplateBinding Padding}'>
                    <ContentPresenter ContentSource='Header' HorizontalAlignment='Center'/>
                  </Border>
                  <ControlTemplate.Triggers>
                    <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='Line' Property='Background' Value='#F5F7FA'/></Trigger>
                    <Trigger Property='IsSelected' Value='True'><Setter Property='Foreground' Value='#24558A'/><Setter TargetName='Line' Property='BorderBrush' Value='#5982B3'/></Trigger>
                    <Trigger Property='IsEnabled' Value='False'><Setter Property='Opacity' Value='0.45'/></Trigger>
                  </ControlTemplate.Triggers>
                </ControlTemplate></Setter.Value></Setter>
              </Style>
            </ResourceDictionary>");
            window.Resources.MergedDictionaries.Add(resources);
        }
    }
}
